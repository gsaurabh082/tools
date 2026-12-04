import unittest
from unittest.mock import Mock

from fastapi_app import _build_story_issue_payload


class StoryCreationTests(unittest.TestCase):
    def test_payload_resolves_assignee_reporter_and_fix_version(self):
        client = Mock()
        client.api_version = 3
        client.mode = "cloud"
        client.request.side_effect = [
            [{"displayName": "Ada Lovelace", "accountId": "assignee-1"}],
            {"accountId": "reporter-1"},
            [{"id": "version-7", "name": "Release 7"}],
        ]

        payload = _build_story_issue_payload(
            client,
            "SD",
            "Add audit trail",
            "Record each change",
            "Ada Lovelace",
            "Release 7",
        )

        fields = payload["fields"]
        self.assertEqual(fields["issuetype"], {"name": "Story"})
        self.assertEqual(fields["assignee"], {"accountId": "assignee-1"})
        self.assertEqual(fields["reporter"], {"accountId": "reporter-1"})
        self.assertEqual(fields["fixVersions"], [{"id": "version-7"}])
        self.assertEqual(fields["description"]["type"], "doc")
        self.assertEqual(client.request.call_args_list[1].args, ("GET", "/rest/api/3/myself"))


if __name__ == "__main__":
    unittest.main()