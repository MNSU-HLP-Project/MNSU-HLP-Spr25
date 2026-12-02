from django.contrib.auth.models import User
from django.test import TestCase

from .models import Entry, Prompt, PromptResponse
from .serializers import EntrySerializer, PromptResponseSerializer


class PromptResponsePromptTextTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="teacher", password="test-password")
        self.entry = Entry.objects.create(user=self.user, hlp="8")
        self.prompt = Prompt.objects.create(prompt="What did you observe?")
        self.response = PromptResponse.objects.create(
            entry_obj=self.entry,
            prompt=str(self.prompt.id),
            reflection="The student participated.",
        )
        self.entry.prompt_responses.add(self.response)

    def test_serializer_resolves_legacy_prompt_id_to_prompt_text(self):
        serialized = PromptResponseSerializer(self.response).data

        self.assertEqual(serialized["prompt"], self.prompt.prompt)

    def test_entry_update_saves_prompt_text_instead_of_prompt_id(self):
        serializer = EntrySerializer(
            self.entry,
            data={
                "prompt_responses": [
                    {
                        "id": self.response.id,
                        "prompt": self.prompt.id,
                        "reflection": "The student participated actively.",
                        "entry_obj": self.entry.id,
                    }
                ]
            },
            partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        self.response.refresh_from_db()

        self.assertEqual(self.response.prompt, self.prompt.prompt)