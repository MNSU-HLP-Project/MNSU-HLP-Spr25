from rest_framework.decorators import api_view, permission_classes, renderer_classes
from rest_framework.response import Response
from .models import Entry, Prompt, PromptResponse, TeacherComment, HLPAssignment
from .serializers import (EntrySerializer, EntryCreateSerializer, PromptSerializer,
                          PromptResponseSerializer,
                          TeacherCommentSerializer, HLPAssignmentSerializer)
from rest_framework import serializers

from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework import status
from rest_framework.renderers import JSONRenderer
from django.db.models import Q
from django.contrib.auth.models import User
from datetime import date
from django.utils import timezone
from user_auth.models import SupervisorClass
from user_auth.email_utils import send_notification_email
import logging

logger = logging.getLogger(__name__)


@api_view(["GET"])
def get_entries(request):
    try:
        entries = Entry.objects.all()
        serializer = EntrySerializer(entries, many=True)

        response_data = {
            "No of entries found": entries.count(),
            "entries": serializer.data
        }

        return Response(response_data)
    except Exception as e:
        print(f"Error in get_entries: {str(e)}")
        return Response({"error": f"Error fetching entries: {str(e)}"}, status=500)

@api_view(["POST"])
def edit_entry(request):
    user = request.user
    data = request.data.copy()

    # Get the entry ID from the request (assuming it's sent as 'id')
    entry_id = data.get('id')
    if not entry_id:
        return Response({'error': "Entry ID is required"}, status=status.HTTP_400_BAD_REQUEST)

    try:
        entry = Entry.objects.get(id=entry_id, user=user)  # optional: ensure user owns the entry
    except Entry.DoesNotExist:
        return Response({'error': "Entry not found"}, status=status.HTTP_404_NOT_FOUND)

    # Track previous status before update
    previous_status = entry.status

    # Check if this is a revision of a previously reviewed entry
    was_revision_needed = entry.status == 'revision'

    # If this was a revision, update the status to 'revised' to indicate it's a resubmission
    if was_revision_needed:
        data['status'] = 'revised'
        print(f"Entry {entry_id} was revised after feedback and is now marked as revised")

    # Now update it by passing instance
    serializer = EntrySerializer(entry, data=data, partial=True)  # partial=True allows partial updates
    if serializer.is_valid():
        updated_entry = serializer.save()

        # If a draft was just submitted (status changed from draft to pending), notify supervisor
        new_status = updated_entry.status
        if previous_status == 'draft' and new_status == 'pending':
            try:
                if updated_entry.sup_class and updated_entry.sup_class.user and updated_entry.sup_class.user.email:
                    supervisor = updated_entry.sup_class.user
                    teacher = updated_entry.user
                    teacher_name = teacher.get_full_name() or teacher.username
                    subject = f"New HLP Entry Submitted by {teacher_name}"
                    html_message = f"""
                    <p>Hello {supervisor.get_full_name() or supervisor.username},</p>
                    <p><strong>{teacher_name}</strong> has submitted a new HLP entry for your review.</p>
                    <ul>
                        <li><strong>Date:</strong> {updated_entry.date}</li>
                        <li><strong>HLP:</strong> {updated_entry.hlp}</li>
                        <li><strong>Type:</strong> {updated_entry.get_entry_type_display()}</li>
                        <li><strong>Week:</strong> {updated_entry.week_number}</li>
                    </ul>
                    <p>Please log in to MyHLPTracker to review the entry.</p>
                    """
                    send_notification_email(supervisor.email, subject, html_message)
            except Exception as e:
                logger.warning(f"Failed to send supervisor notification for draft submission {entry_id}: {str(e)}")

        # Add a note in the response if this was a revision
        response_data = serializer.data
        if was_revision_needed:
            response_data['was_revised'] = True
            response_data['message'] = "Entry was revised and is now pending review again"

        return Response(response_data)

    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_entry(request):
    try:
        # Add the current user to the data if not provided
        data = request.data.copy()
        if 'user' not in data:
            data['user'] = request.user.id

        # Ensure required fields are present
        required_fields = ['hlp', 'date', 'prompt_responses']
        missing_fields = [field for field in required_fields if field not in data or not data[field]]

        if missing_fields:
            print(f"Missing required fields: {missing_fields}")
            return Response({"error": f"Missing required fields: {', '.join(missing_fields)}"}, status=400)

        serializer = EntryCreateSerializer(data=request.data, context={'request': request})

        if serializer.is_valid():
            try:
                entry = serializer.save()

                # Notify supervisor — skip for drafts
                if entry.status != 'draft':
                    try:
                        print(f"[EMAIL] Entry created. sup_class={entry.sup_class}, sup_user={entry.sup_class.user if entry.sup_class else None}")
                        if entry.sup_class and entry.sup_class.user and entry.sup_class.user.email:
                            supervisor = entry.sup_class.user
                            teacher = entry.user
                            teacher_name = teacher.get_full_name() or teacher.username
                            subject = f"New HLP Entry Submitted by {teacher_name}"
                            html_message = f"""
                            <p>Hello {supervisor.get_full_name() or supervisor.username},</p>
                            <p><strong>{teacher_name}</strong> has submitted a new HLP entry for your review.</p>
                            <ul>
                                <li><strong>Date:</strong> {entry.date}</li>
                                <li><strong>HLP:</strong> {entry.hlp}</li>
                                <li><strong>Type:</strong> {entry.get_entry_type_display()}</li>
                                <li><strong>Week:</strong> {entry.week_number}</li>
                            </ul>
                            <p>Please log in to MyHLPTracker to review the entry.</p>
                            """
                            print(f"[EMAIL] Sending supervisor notification to {supervisor.email}")
                            result = send_notification_email(supervisor.email, subject, html_message)
                            print(f"[EMAIL] Send result: {result}")
                        else:
                            print(f"[EMAIL] Skipped: no supervisor email found")
                    except Exception as e:
                        print(f"[EMAIL] Error sending supervisor notification: {str(e)}")
                        logger.warning(f"Failed to send supervisor notification for entry {entry.id}: {str(e)}")

                # Return the full entry with all nested data
                return_serializer = EntrySerializer(entry)
                return Response(
                    {"message": "Entry has been created successfully!", "entry": return_serializer.data},
                    status=201
                )

            except Exception as e:
                print(f"Error saving entry: {str(e)}")
                return Response({"error": f"Error saving entry: {str(e)}"}, status=500)
        else:
            print(f"Validation errors: {serializer.errors}")
            return Response({"error": "Failed to create entry", "details": serializer.errors}, status=400)
    except Exception as e:
        print(f"Unexpected error in create_entry: {str(e)}")
        return Response({"error": f"Unexpected error: {str(e)}"}, status=500)



@api_view(["DELETE"])
def delete_entry(request, id):
    entry = get_object_or_404(Entry, id=id)  # Correct function name
    entry.delete()
    return Response({"message": "Entry deleted successfully!"}, status=204)


@api_view(["GET"])
def get_entries_by_date(request):
    """Retrieve entries based on date"""
    date = request.GET.get("date", "").strip()  # Get date from query parameters

    if not date:
        return Response({"error": "Date parameter is required"}, status=400)

    try:
        # Ensure the date is in a valid format (YYYY-MM-DD)
        from datetime import datetime
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return Response({"error": "Invalid date format. Use YYYY-MM-DD."}, status=400)

    # Filter entries by date
    entries = Entry.objects.filter(date=date)

    if not entries.exists():
        return Response({"error": f"No entries found for date '{date}'"}, status=404)

    serializer = EntrySerializer(entries, many=True)
    return Response(serializer.data, status=200)

@api_view(["GET"])
def get_entries_by_hlp(request):
    """Retrieve entries based on hlp"""
    hlp = request.GET.get("hlp", "").strip()  # Get hlp from query parameters

    if not hlp:
        return Response({"error": "hlp parameter is required"}, status=400)

    try:
        hlp = int(hlp)  # Convert hlp to integer
    except ValueError:
        return Response({"error": "hlp must be an integer"}, status=400)

    # Filter entries by hlp
    entries = Entry.objects.filter(hlp=hlp)

    if not entries.exists():
        return Response({"error": f"No entries found for hlp '{hlp}'"}, status=404)

    serializer = EntrySerializer(entries, many=True)

    response_data = {
        "record_found" : entries.count(),
        "entries": serializer.data
    }

    return Response(response_data, status=200)


@api_view(["GET"])
def get_entries_by_lookfor_number(request):
    """Retrieve entries based on lookfor_number"""
    lookfor_number = request.GET.get("lookfor_number", "").strip()  # Get hlp from query parameters

    if not lookfor_number:
        return Response({"error": "lookfor_number parameter is required"}, status=400)

    try:
        lookfor_number= int(lookfor_number)  # Convert to integer
    except ValueError:
        return Response({"error": "lookfor_number must be an integer"}, status=400)

    # Filter entries by lookfor_number
    entries = Entry.objects.filter(lookfor_number= lookfor_number)

    if not entries.exists():
        return Response({"error": f"No entries found for lookfor_number '{lookfor_number}'"}, status=404)

    serializer = EntrySerializer(entries, many=True)

    response_data = {
        "record_found" : entries.count(),
        "entries": serializer.data
    }

    return Response(response_data, status=200)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
@renderer_classes([JSONRenderer])
def get_entries_by_supervisor_students(request):
    try:
        user = request.user

        # For testing/development, if user doesn't have supervisor attribute,
        # return all entries from all users
        if not hasattr(user, 'supervisor'):
            student_users = User.objects.all()
        else:
            # Normal flow for supervisors
            supervisor = user.supervisor
            student_teachers = supervisor.student_teachers.all()
            student_users = [st.user for st in student_teachers]
    except Exception as e:
        print(f"Error getting student users: {str(e)}")
        # Fallback to all users for testing
        student_users = User.objects.all()

    # Get filter parameters
    hlp = request.GET.get('hlp', None)
    week = request.GET.get('week', None)
    status_filter = request.GET.get('status', None)
    student_id = request.GET.get('student_id', None)

    # Start with base query — supervisors never see drafts
    query = Q(user__in=student_users) & ~Q(status='draft')

    # Apply filters if provided
    if hlp:
        query &= Q(hlp=hlp)
    if week:
        query &= Q(week_number=week)
    if status_filter:
        if status_filter == 'pending':
            query &= Q(status__in=['pending', 'revised'])
        else:
            query &= Q(status=status_filter)
    if student_id:
        query &= Q(user_id=student_id)

    entries = Entry.objects.filter(query).order_by('-created_at')
    serializer = EntrySerializer(entries, many=True)

    return Response(serializer.data, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_draft_entry(request):
    """Return the current user's draft for a given HLP, if one exists."""
    hlp = request.GET.get('hlp', None)
    if not hlp:
        return Response({"error": "hlp parameter is required"}, status=400)

    draft = Entry.objects.filter(user=request.user, hlp=hlp, status='draft').order_by('-updated_at').first()
    if not draft:
        return Response({"draft": None}, status=200)

    serializer = EntrySerializer(draft)
    return Response({"draft": serializer.data}, status=200)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_student_entries(request):
    """Get entries for the current student"""
    user = request.user

    # Get filter parameters
    hlp = request.GET.get('hlp', None)
    week = request.GET.get('week', None)
    status_filter = request.GET.get('status', None)
    entry_type = request.GET.get('entry_type', None)

    # Start with base query
    query = Q(user=user)

    # Apply filters if provided
    if hlp:
        query &= Q(hlp=hlp)
    if week:
        query &= Q(week_number=week)
    if status_filter:
        if status_filter == 'pending':
            query &= Q(status__in=['pending', 'revised'])
        else:
            query &= Q(status=status_filter)
    if entry_type:
        query &= Q(entry_type=entry_type)

    entries = Entry.objects.filter(query).order_by('-created_at')
    serializer = EntrySerializer(entries, many=True)

    return Response(serializer.data, status=status.HTTP_200_OK)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_entry_detail(request, entry_id):
    """Get detailed information about a specific entry"""
    user = request.user

    # Get the entry
    entry = get_object_or_404(Entry, id=entry_id)

    # For development/testing, allow any user to view any entry

    # In production, uncomment this code to enforce permissions
    # is_owner = entry.user == user
    # is_supervisor = hasattr(user, 'supervisor') and entry.user in [st.user for st in user.supervisor.student_teachers.all()]
    # if not (is_owner or is_supervisor):
    #     return Response({'error': 'You do not have permission to view this entry.'},
    #                     status=status.HTTP_403_FORBIDDEN)

    serializer = EntrySerializer(entry)
    return Response(serializer.data, status=status.HTTP_200_OK)

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def add_teacher_comment(request, entry_id):
    """Add a teacher comment to an entry"""
    user = request.user

    try:
        # Get the entry
        entry = get_object_or_404(Entry, id=entry_id)

        # For development/testing, allow any user to comment
        if not hasattr(user, 'supervisor'):

            # Create a dummy supervisor ID for testing
            supervisor_id = 1
            # Skip student check for testing
            student_check_passed = True
        else:
            # Normal flow for supervisors
            supervisor_id = user.supervisor.id
            # Check if this supervisor can comment on this entry
            student_users = [st.user for st in user.supervisor.student_teachers.all()]
            owns_entry_class = (
                entry.sup_class_id is not None and entry.sup_class.user_id == user.id
            )
            student_check_passed = entry.user in student_users or owns_entry_class

            if not student_check_passed:
                return Response({'error': 'You cannot comment on entries from students not assigned to you.'},
                            status=status.HTTP_403_FORBIDDEN)
    except Exception as e:
        print(f"Error in permission check: {str(e)}")
        # For development, allow the operation to continue
        supervisor_id = 1
        student_check_passed = True

    # Create the comment
    data = request.data.copy()
    data['entry'] = entry_id
    data['supervisor'] = supervisor_id  # Use the supervisor_id we determined earlier
    # Use timezone-aware date to ensure consistency with Django settings
    data['date'] = timezone.now().date()

    # Check if this is for a specific prompt response
    prompt_response_id = data.get('prompt_response', None)
    if prompt_response_id:
        # Verify the prompt response belongs to this entry
        prompt_response = get_object_or_404(PromptResponse, id=prompt_response_id, entry=entry)
        data['prompt_response'] = prompt_response.id

    serializer = TeacherCommentSerializer(data=data)
    if serializer.is_valid():
        comment = serializer.save()

        # Notify teacher that feedback was received
        try:
            teacher = entry.user
            if teacher and teacher.email:
                supervisor_user = request.user
                supervisor_name = supervisor_user.get_full_name() or supervisor_user.username
                teacher_name = teacher.get_full_name() or teacher.username
                subject = "You have received feedback on your HLP Entry"
                html_message = f"""
                <p>Hello {teacher_name},</p>
                <p>Your supervisor <strong>{supervisor_name}</strong> has provided feedback on your HLP entry.</p>
                <ul>
                    <li><strong>Entry Date:</strong> {entry.date}</li>
                    <li><strong>HLP:</strong> {entry.hlp}</li>
                    <li><strong>Score:</strong> {comment.score}</li>
                    <li><strong>Comment:</strong> {comment.comment}</li>
                </ul>
                <p>Please log in to MyHLPTracker to view the full feedback.</p>
                """
                send_notification_email(teacher.email, subject, html_message)
        except Exception as e:
            logger.warning(f"Failed to send teacher notification for comment {comment.id}: {str(e)}")

        return Response(serializer.data, status=status.HTTP_201_CREATED)

    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def update_entry_status(request, entry_id):
    """Update the status of an entry (approve or request revision)"""
    user = request.user

    try:
        # Get the entry
        entry = get_object_or_404(Entry, id=entry_id)

        # For development/testing, allow any user to update status
        if not hasattr(user, 'supervisor'):
            # Skip student check for testing
            student_check_passed = True
        else:
            # Normal flow for supervisors
            # Check if this supervisor can update this entry
            student_users = [st.user for st in user.supervisor.student_teachers.all()]
            owns_entry_class = (
                entry.sup_class_id is not None and entry.sup_class.user_id == user.id
            )
            student_check_passed = entry.user in student_users or owns_entry_class

            if not student_check_passed:
                return Response({'error': 'You cannot update entries from students not assigned to you.'},
                            status=status.HTTP_403_FORBIDDEN)

        # Update the status
        new_status = request.data.get('status', None)
        if not new_status or new_status not in [s[0] for s in Entry.STATUS_CHOICES]:
            return Response({'error': 'Invalid status value.'}, status=status.HTTP_400_BAD_REQUEST)

        entry.status = new_status
        entry.save()

        # Notify teacher when supervisor approves or requests revision
        if new_status in ('approved', 'revision'):
            try:
                teacher = entry.user
                if teacher and teacher.email:
                    supervisor_name = user.get_full_name() or user.username
                    teacher_name = teacher.get_full_name() or teacher.username
                    if new_status == 'approved':
                        subject = "Your HLP Entry has been Approved"
                        status_line = "Your entry has been <strong>approved</strong> by your supervisor."
                    else:
                        subject = "Your HLP Entry Needs Revision"
                        status_line = "Your supervisor has requested <strong>revisions</strong> on your entry."
                    html_message = f"""
                    <p>Hello {teacher_name},</p>
                    <p>{status_line}</p>
                    <ul>
                        <li><strong>Supervisor:</strong> {supervisor_name}</li>
                        <li><strong>Entry Date:</strong> {entry.date}</li>
                        <li><strong>HLP:</strong> {entry.hlp}</li>
                    </ul>
                    <p>Please log in to MyHLPTracker to view the details.</p>
                    """
                    send_notification_email(teacher.email, subject, html_message)
            except Exception as e:
                logger.warning(f"Failed to send status notification for entry {entry_id}: {str(e)}")

        return Response({'message': f'Entry status updated to {new_status}.'}, status=status.HTTP_200_OK)

    except Exception as e:
        print(f"Error updating entry status: {str(e)}")
        return Response({'error': f'Error updating entry status: {str(e)}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_prompts(request):
    """Get all prompts available to the user"""
    user = request.user

    try:
        # Get the user's organization
        if hasattr(user, 'extend_user') and user.extend_user.org:
            # Get prompts from the user's organization
            org = user.extend_user.org
            prompts = org.get_all_prompts()
        else:
            # If user has no organization, get all prompts
            prompts = Prompt.objects.all()

        serializer = PromptSerializer(prompts, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
    except Exception as e:
        print(f"Error in get_prompts: {str(e)}")
        # Return empty list instead of error
        return Response([], status=status.HTTP_200_OK)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_entries_by_class(request, class_id):
    try:
        sup_class = SupervisorClass.objects.get(id=class_id)
    except SupervisorClass.DoesNotExist:
        return Response({"error": "Class not found"}, status=404)

    # Get all students in this class
    students = sup_class.students.all()

    # Get all entries from those students
    entries = Entry.objects.filter(user__in=students).order_by('-created_at')
    serializer = EntrySerializer(entries, many=True)
    return Response(serializer.data, status=200)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_entries_by_student(request, student_id):

    try:
        student = User.objects.get(id=student_id)
        entries = Entry.objects.filter(user=student).order_by('-created_at')
        serializer = EntrySerializer(entries, many=True)
        return Response(serializer.data, status=200)
    except User.DoesNotExist:
        return Response({"error": "Student not found"}, status=404)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_entries_by_class_and_student(request, class_id, student_id):
    entries = Entry.objects.filter(user__id=student_id, sup_class__id=class_id)
    serializer = EntrySerializer(entries, many=True)
    return Response(serializer.data, status=200)




@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def get_entry_by_id(request, entry_id):
    try:
        entry = Entry.objects.get(id=entry_id)

        if request.method == "GET":
            serializer = EntrySerializer(entry)
            return Response(serializer.data)

        elif request.method == "PATCH":
            serializer = EntrySerializer(entry, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            print("Serializer Errors:", serializer.errors)
            return Response(serializer.errors, status=400)

    except Entry.DoesNotExist:
        return Response({"error": "Entry not found"}, status=404)


# ── HLP Assignment Views ──────────────────────────────────────────────────────

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_hlp_assignment(request):
    """Supervisor creates an HLP assignment for a class or specific students."""
    data = request.data.copy()
    data['supervisor'] = request.user.id

    serializer = HLPAssignmentSerializer(data=data)
    if serializer.is_valid():
        assignment = serializer.save(supervisor=request.user)
        return Response(HLPAssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_supervisor_assignments(request):
    """Return all HLP assignments created by the requesting supervisor."""
    class_id = request.GET.get('class_id', None)
    qs = HLPAssignment.objects.filter(supervisor=request.user)
    if class_id:
        qs = qs.filter(sup_class__id=class_id)
    serializer = HLPAssignmentSerializer(qs, many=True)
    return Response(serializer.data, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_student_assignments(request):
    """Return HLP assignments visible to the requesting student.

    An assignment is visible if:
    - students list is empty (whole-class assignment), OR
    - the student is explicitly in the students list.
    """
    user = request.user
    try:
        sup_class = SupervisorClass.objects.get(students__id=user.id)
    except SupervisorClass.DoesNotExist:
        return Response([], status=status.HTTP_200_OK)

    from django.db.models import Q
    qs = HLPAssignment.objects.filter(sup_class=sup_class).filter(
        Q(students__isnull=True) | Q(students=user)
    ).distinct()

    serializer = HLPAssignmentSerializer(qs, many=True)
    return Response(serializer.data, status=status.HTTP_200_OK)


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def delete_hlp_assignment(request, assignment_id):
    """Supervisor deletes one of their assignments."""
    try:
        assignment = HLPAssignment.objects.get(id=assignment_id, supervisor=request.user)
    except HLPAssignment.DoesNotExist:
        return Response({"error": "Assignment not found."}, status=status.HTTP_404_NOT_FOUND)
    assignment.delete()
    return Response({"message": "Assignment deleted."}, status=status.HTTP_204_NO_CONTENT)
