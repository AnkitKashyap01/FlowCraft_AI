# Connector verification

## Google and Microsoft

The HTTP fixture suite covers 32 planned operations across these ten connector types. The workflow integration test runs a Google Sheets read and an Excel Online append through separate Temporal workers and verifies that rows pass between nodes.

| Connector | Contract coverage | Live verification |
| --- | --- | --- |
| Google Sheets | 4 operations | Pending Google OAuth app and test spreadsheet |
| Gmail | 3 operations | Pending Google OAuth app and test inbox |
| Google Drive | 3 operations | Pending Google OAuth app and test folder |
| Google Calendar | 3 operations | Pending Google OAuth app and test calendar |
| Google Docs | 3 operations | Pending Google OAuth app and test document |
| Outlook | 3 operations | Pending Microsoft OAuth app, tenant consent and test mailbox |
| Excel Online | 3 operations | Pending Microsoft OAuth app, tenant consent and test workbook |
| OneDrive | 3 operations | Pending Microsoft OAuth app, tenant consent and test library |
| Microsoft Teams | 3 operations | Pending Microsoft OAuth app, tenant consent and test channel |
| SharePoint | 4 operations | Pending Microsoft OAuth app, tenant consent and test list |

Save the provider object ID, workflow version ID and run ID for each live result. Verify that a revoked or expired credential surfaces a reconnection requirement and that an uncertain write is marked **Needs review** before another attempt.


## Additional services

| Connector | Contract coverage | Live verification |
| --- | --- | --- |
| Slack | 2 operations | Pending bot token and dedicated channel |
| Notion | 3 operations | Pending integration token and shared data source |
| GitHub | 3 operations | Pending fine-grained token and dedicated issue repository |
| Jira Cloud | 3 operations | Pending Cloud credentials and dedicated project |
| Trello | 4 operations | Pending API credentials and dedicated board |
| Discord | 1 operation | Pending dedicated incoming webhook |
| HTTP Request | 1 operation | Pending controlled endpoint and credentials for authenticated modes |
| SMTP Email | 2 operations | Pending dedicated SMTP account and test inbox |
