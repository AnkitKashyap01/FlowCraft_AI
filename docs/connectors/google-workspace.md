# Google Workspace connections

Create a Web application OAuth client for dedicated test accounts. Enable the Google Sheets, Gmail, Google Drive, Google Calendar and Google Docs APIs you plan to use. Register the callback URI `http://localhost:8000/api/v1/connections/oauth/google/callback` for the default local API address. If you change `API_PUBLIC_URL`, register the callback under the new address.

Set `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` in the local `.env`. Restart the stack after changing the configuration. Add a Google account from the workspace Connections panel. In draft settings, choose that connection and browse authorized resources. Ask the provider admin to enable any required APIs or consent for restricted scopes.

Use a dedicated spreadsheet, shared test folder, calendar, inbox and document. For each node, start with list or read operations and then run the write operations against those test resources. Check the provider result against the workflow run and node output.

Provider setup follows the [Google web application OAuth guide](https://developers.google.com/identity/protocols/oauth2/web-server).
