from rest_framework import serializers
from user_auth.models import SupervisorClass
from .models import Entry, TeacherComment, Prompt, PromptResponse, HLPAssignment
from django.contrib.auth.models import User


def resolve_prompt_text(value):
    if isinstance(value, int) or (isinstance(value, str) and value.isdecimal()):
        prompt = Prompt.objects.filter(pk=int(value)).first()
        if prompt:
            return prompt.prompt
    return value


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'last_name', 'email']

class PromptSerializer(serializers.ModelSerializer):
    class Meta:
        model = Prompt
        fields = '__all__'

class PromptResponseSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField()
    teacher_comments = serializers.SerializerMethodField()

    class Meta:
        model = PromptResponse
        fields = ['id', 'prompt', 'reflection', 'teacher_comments', 'entry_obj']

    def get_teacher_comments(self, obj):
        comments = obj.teacher_comments.all()
        return TeacherCommentSerializer(comments, many=True).data

    def to_representation(self, instance):
        representation = super().to_representation(instance)
        representation['prompt'] = resolve_prompt_text(representation['prompt'])
        return representation

class TeacherCommentSerializer(serializers.ModelSerializer):
    supervisor_name = serializers.SerializerMethodField()

    class Meta:
        model = TeacherComment
        fields = [
            'id', 'entry', 'supervisor', 'supervisor_name', 'comment', 'score', 'date', 'seen', 'prompt_response',
            'criterion_self_rating', 'criterion_hlp_alignment', 'criterion_evidence_growth',
            'criterion_specific_evidence', 'criterion_next_steps', 'criterion_organization',
        ]

    def get_supervisor_name(self, obj):
        if obj.supervisor and obj.supervisor.user:
            return f"{obj.supervisor.user.first_name} {obj.supervisor.user.last_name}"
        return ""

class EntrySerializer(serializers.ModelSerializer):
    user_detail = UserSerializer(source='user', read_only=True)
    prompt_responses = PromptResponseSerializer(many=True)
    teacher_comments = serializers.SerializerMethodField()

    class Meta:
        model = Entry
        fields = [
            'id', 'user_detail', 'prompt_responses', 'teacher_comments',
            'hlp', 'lookfor_number', 'score', 'date', 'status', 'entry_type', 'week_number'
        ]
    
    def get_teacher_comments(self, obj):
        comments = TeacherComment.objects.filter(entry=obj, prompt_response=None)
        return TeacherCommentSerializer(comments, many=True).data

    def update(self, instance, validated_data):
        prompt_responses_data = validated_data.pop('prompt_responses', [])
        # Ensure score is set to '0' if not provided or empty
        score = validated_data.get('score', None)
        if score in [None, '', 'NA', '-1']:
            validated_data['score'] = '0'
        # Update Entry fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        # Process prompt_responses
        updated_responses = []
        if prompt_responses_data:
            for response_data in prompt_responses_data:
                response_id = response_data.get('id')
                if response_id:
                    pr_instance = PromptResponse.objects.filter(id=response_id).first()
                    if pr_instance:
                        for attr, val in response_data.items():
                            if attr == 'prompt':
                                val = resolve_prompt_text(val)
                            setattr(pr_instance, attr, val)
                        pr_instance.save()
                        updated_responses.append(pr_instance)
                else:
                    new_pr = PromptResponse.objects.create(**response_data, entry_obj=instance)
                    updated_responses.append(new_pr)

            instance.prompt_responses.set(updated_responses)  # update the M2M field

        return instance

# Create Entry with nested objects
class EntryCreateSerializer(serializers.ModelSerializer):
    prompt_responses = serializers.ListField(child=serializers.JSONField(), required=True)

    class Meta:
        model = Entry
        fields = [

            'user', 'hlp', 'lookfor_number', 'score', 'date', 'comments', 'week_number', 'prompt_responses', 'entry_type', 'status'
        ]  # user will be taken from request context

    def create(self, validated_data):
        prompt_responses_data = validated_data.pop('prompt_responses', [])
        # Ensure score is set to '0' if not provided or empty
        score = validated_data.get('score', None)
        if score in [None, '', 'NA', '-1']:
            validated_data['score'] = '0'
        request = self.context.get('request')
        try:
            # Get user and class
            user = request.user
            sup_class = SupervisorClass.objects.get(students__id=user.id)

            # Set user and sup_class on entry
            validated_data['user'] = user
            validated_data['sup_class'] = sup_class

            # Create the entry
            entry = Entry.objects.create(**validated_data)

            # Handle prompt responses
            for prompt_response_data in prompt_responses_data:
                prompt_id = prompt_response_data.get('prompt')
                if not prompt_id:
                    continue

                try:
                    prompt = Prompt.objects.get(id=prompt_id)
                except Prompt.DoesNotExist:
                    prompt_text = "Reflection prompt"
                    if prompt_id == 1:
                        prompt_text = "How did you implement this HLP in your teaching?"
                    elif prompt_id == 2:
                        prompt_text = "What challenges did you face?"
                    elif prompt_id == 3:
                        prompt_text = "What would you do differently next time?"
                    prompt = Prompt.objects.create(id=prompt_id, prompt=prompt_text)

                # Create the prompt response
                response = PromptResponse.objects.create(
                    entry_obj = entry,
                    prompt=prompt.prompt,
                    reflection=prompt_response_data.get('reflection', '')
                )
                entry.prompt_responses.add(response)

            return entry

        except SupervisorClass.DoesNotExist:
            raise serializers.ValidationError("Student is not enrolled in any class.")
        except Exception as e:
            print(f"Error creating entry: {str(e)}")
            raise serializers.ValidationError(f"Error creating entry: {str(e)}")


class HLPAssignmentSerializer(serializers.ModelSerializer):
    students = UserSerializer(many=True, read_only=True)
    student_ids = serializers.ListField(child=serializers.IntegerField(), write_only=True, required=False)
    class_name = serializers.SerializerMethodField()

    class Meta:
        model = HLPAssignment
        fields = [
            'id', 'supervisor', 'sup_class', 'class_name',
            'students', 'student_ids',
            'hlp', 'lookfor_number', 'due_date', 'note', 'created_at',
        ]
        read_only_fields = ['supervisor', 'created_at']

    def get_class_name(self, obj):
        return obj.sup_class.name if obj.sup_class else ''

    def create(self, validated_data):
        student_ids = validated_data.pop('student_ids', [])
        assignment = HLPAssignment.objects.create(**validated_data)
        if student_ids:
            students = User.objects.filter(id__in=student_ids)
            assignment.students.set(students)
        return assignment
