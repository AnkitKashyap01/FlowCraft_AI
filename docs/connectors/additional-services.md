# Additional connectors

Add a credential under **Connections**. Use a dedicated test account and destinations for write verification. Owners can replace credentials on the existing connection so saved drafts keep their bindings.

| Connector | Setup and test resource |
| --- | --- |
| Slack | Enter an app bot token with conversation-read and chat-write permissions. Add the bot to a dedicated test channel and verify listing and posting. |
| Notion | Enter an internal integration token. Share a test page and data source with the integration. Verify page retrieval, the data-source query and page creation. |
| GitHub | Enter a fine-grained token with issue permissions on a dedicated test repository. Verify issue listing, creation and comments. |
| Jira Cloud | Enter the Atlassian Cloud domain, account email and API token. Use a test project and issue type, then verify project listing and issue read and creation. |
| Trello | Enter the API key and user token. Use a test board with two lists, then verify board and list selection, card creation and card movement. |
| Discord | Enter an incoming webhook URL for a dedicated channel. Test the connection and verify the posted message. |
| HTTP Request | An owner approves each destination domain in Connections. Use a controlled public endpoint. Choose unauthenticated access or a saved Basic, bearer, header key or generic OAuth2 client-credentials connection. |
| SMTP Email | Enter the SMTP host, port `465` or `587`, username, password and sender address. Verify TLS login and sending to a test inbox. |

Authenticated HTTP requests use HTTPS. The worker checks every destination and redirect, resolves the approved domain to a public address, and connects to that address. Redirects to a different origin use a fresh request without the original authentication headers.

Provider references are available for [Slack](https://docs.slack.dev/reference/methods/conversations.list/), [Notion](https://developers.notion.com/reference/query-a-data-source), [GitHub](https://docs.github.com/en/rest/issues/issues), [Jira](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/), [Trello](https://developer.atlassian.com/cloud/trello/rest/api-group-cards/), and [Discord](https://docs.discord.com/developers/resources/webhook).
