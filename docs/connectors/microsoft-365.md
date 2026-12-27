# Microsoft 365 connections

Register a Web application in the test Microsoft Entra tenant and add the delegated Microsoft Graph permissions for Outlook, Excel Online, OneDrive, Teams and SharePoint actions. Use an organizational account with access to the test resources. Register the callback URI `http://localhost:8000/api/v1/connections/oauth/microsoft/callback` for the default local API address.

Set `MICROSOFT_OAUTH_CLIENT_ID`, `MICROSOFT_OAUTH_CLIENT_SECRET` and `MICROSOFT_OAUTH_TENANT_ID` in the local `.env`. Restart the stack after changing the configuration. Add a Microsoft account in Connections, grant consent, and use the resource selectors in node settings. Work with the test tenant admin for permissions that need consent.

Use a dedicated mailbox, workbook and table, file library, Teams channel and SharePoint list. Verify reads first. Run writes against those test resources and compare the Graph result and the run history.

See the [Microsoft authorization code flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow) and the [Microsoft Graph v1.0 reference](https://learn.microsoft.com/en-us/graph/api/overview?view=graph-rest-1.0).
