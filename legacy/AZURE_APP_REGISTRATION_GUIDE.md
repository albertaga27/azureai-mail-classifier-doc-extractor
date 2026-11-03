# Azure App Registration Setup Guide

> Archived demo instructions. Do not apply these permissions or credential practices
> to the current FNOL solution; use the [current infrastructure setup](../infra/README.md).

## Create Azure App Registration for Office 365 Mailbox Access

This guide walks you through creating an Azure App Registration that allows your Python application to access Office 365 mailboxes using Microsoft Graph API.

---

## Prerequisites

- **Azure subscription** with access to Microsoft Entra ID (Azure AD)
- **Global Administrator** or **Application Administrator** role in your tenant
- **Office 365 mailbox** that you want to access

---

## Step-by-Step Instructions

### Step 1: Sign in to Azure Portal

1. Go to [https://portal.azure.com](https://portal.azure.com)
2. Sign in with your Azure account

### Step 2: Navigate to Microsoft Entra ID (Azure AD)

1. In the Azure Portal, search for **"Microsoft Entra ID"** or **"Azure Active Directory"** in the top search bar
2. Click on **Microsoft Entra ID** from the results

### Step 3: Create a New App Registration

1. In the left sidebar, click on **App registrations**
2. Click **+ New registration** at the top

3. Fill in the registration form:
   - **Name**: `Mail Document Classifier` (or any descriptive name)
   - **Supported account types**: 
     - Select **"Accounts in this organizational directory only (Single tenant)"**
     - This is the most secure option for internal applications
   - **Redirect URI**: Leave blank (not needed for daemon/service apps)

4. Click **Register**

5. **Save these values** from the Overview page:
   - **Application (client) ID** → This is your `MICROSOFT_CLIENT_ID`
   - **Directory (tenant) ID** → This is your `MICROSOFT_TENANT_ID`

### Step 4: Create a Client Secret

1. In your app registration, click **Certificates & secrets** in the left sidebar
2. Click **+ New client secret**
3. Add a description: `Mail Classifier Secret`
4. Choose an expiration period:
   - **Recommended**: 6 months or 1 year (for better security)
   - **Not recommended**: 24 months (requires less frequent rotation)
5. Click **Add**
6. **IMMEDIATELY COPY THE SECRET VALUE** → This is your `MICROSOFT_CLIENT_SECRET`
   - ⚠️ **WARNING**: You can only see this value once! If you lose it, you'll need to create a new secret.

### Step 5: Configure API Permissions

This is the most critical step for mailbox access.

1. In your app registration, click **API permissions** in the left sidebar
2. Click **+ Add a permission**

#### Add Microsoft Graph Permissions

1. Select **Microsoft Graph**
2. Select **Application permissions** (not Delegated permissions)
   - This allows the app to run without a signed-in user

3. Search for and add these permissions:
   - **Mail.Read** - Read mail in all mailboxes
   - **Mail.ReadWrite** - Read and write mail in all mailboxes (needed to mark as read)
   
4. Click **Add permissions**

#### Optional: Add More Granular Permissions

If you want to limit access to specific mailboxes, you can use:
- **Mail.Read** - Basic read access
- **Mail.ReadWrite** - Read and write access
- **Mail.Send** - Send mail (if you want to send responses)

### Step 6: Grant Admin Consent

⚠️ **CRITICAL STEP** - Application permissions require admin consent

1. Still on the **API permissions** page
2. Click **Grant admin consent for [Your Organization]**
3. Click **Yes** to confirm
4. You should see green checkmarks next to all permissions

### Step 7: Configure Application ID URI (Optional but Recommended)

1. Click **Expose an API** in the left sidebar
2. Click **Set** next to Application ID URI
3. Accept the default value: `api://[your-client-id]`
4. Click **Save**

---

## Step 8: Update Your .env File

Now update your `.env` file with the values you collected:

```bash
# Microsoft Graph API Configuration
MICROSOFT_TENANT_ID="your-tenant-id-here"
MICROSOFT_CLIENT_ID="your-client-id-here"
MICROSOFT_CLIENT_SECRET="your-secret-value-here~DO_NOT_SHARE"

# Office 365 Mailbox
OFFICE365_USER_EMAIL="user@synthetic.invalid"
```

---

## Step 9: Test the Connection

Run the test script to verify your configuration:

```bash
# From the repository root:
cd legacy
python mail_agent.py
```

If successful, you should see:
```
✅ Mail Agent initialized
   User: user@synthetic.invalid
   Container: email-attachments
   Fetch only with attachments: True

📧 Fetching emails from user@synthetic.invalid...
```

---

## Common Issues and Troubleshooting

### Issue 1: "Insufficient privileges to complete the operation"

**Cause**: Admin consent was not granted

**Solution**:
1. Go back to **API permissions** in your app registration
2. Click **Grant admin consent for [Your Organization]**
3. Verify green checkmarks appear

### Issue 2: "The tenant for tenant guid does not exist"

**Cause**: Wrong tenant ID

**Solution**:
1. Verify `MICROSOFT_TENANT_ID` in `.env` matches the **Directory (tenant) ID** from Azure Portal
2. Check for extra spaces or quotes

### Issue 3: "Invalid client secret"

**Cause**: Client secret expired or incorrect

**Solution**:
1. Create a new client secret in **Certificates & secrets**
2. Update `MICROSOFT_CLIENT_SECRET` in `.env`
3. Ensure no extra spaces or characters

### Issue 4: "Access denied" when reading mail

**Cause**: Missing or incorrect permissions

**Solution**:
1. Verify **Application permissions** (not Delegated) were added
2. Ensure **Mail.Read** and **Mail.ReadWrite** are granted
3. Grant admin consent again

### Issue 5: Can't access specific mailbox

**Cause**: User email doesn't exist or is not accessible

**Solution**:
1. Verify the email address in `OFFICE365_USER_EMAIL` is correct
2. Ensure the mailbox exists in your Office 365 tenant
3. Check that the user has an active license

---

## Security Best Practices

### 1. Restrict Mailbox Access (Recommended)

By default, your app can access **ALL mailboxes** in the tenant. To restrict access:

#### Option A: Use Exchange Online Application Access Policies

```powershell
# Connect to Exchange Online
Install-Module -Name ExchangeOnlineManagement
Connect-ExchangeOnline -UserPrincipalName admin@synthetic.invalid

# Create a mail-enabled security group
New-DistributionGroup -Name "MailClassifierAccess" -Type Security

# Add specific users to the group
Add-DistributionGroupMember -Identity "MailClassifierAccess" -Member "user@synthetic.invalid"

# Create application access policy
New-ApplicationAccessPolicy -AppId "your-client-id-here" -PolicyScopeGroupId "MailClassifierAccess" -AccessRight RestrictAccess -Description "Restrict Mail Classifier to specific mailboxes"

# Test the policy
Test-ApplicationAccessPolicy -Identity user@synthetic.invalid -AppId your-client-id-here
```

### 2. Rotate Client Secrets Regularly

- Set calendar reminders before secret expiration
- Create new secrets before old ones expire
- Use Azure Key Vault for production

### 3. Monitor Application Activity

1. Go to **Azure Portal** → **Microsoft Entra ID** → **Enterprise applications**
2. Find your app by name
3. Click **Sign-in logs** to monitor access

### 4. Use Conditional Access Policies

Configure location-based or device-based restrictions:
1. **Azure Portal** → **Microsoft Entra ID** → **Security** → **Conditional Access**
2. Create policies that restrict where the app can be used from

### 5. Implement Least Privilege

- Only request permissions your app actually needs
- Remove unused permissions
- Regularly audit permission usage

---

## Alternative: Delegated Permissions (User Context)

If you want the app to access only a specific user's mailbox when they sign in:

### Configuration Changes:

1. **API Permissions**: Use **Delegated permissions** instead:
   - `Mail.Read` (delegated)
   - `Mail.ReadWrite` (delegated)

2. **Redirect URI**: Add `http://localhost:8080` in app registration

3. **Code Changes**: Use interactive authentication:

```python
from azure.identity import InteractiveBrowserCredential

# Instead of ClientSecretCredential, use:
credential = InteractiveBrowserCredential(
    tenant_id=tenant_id,
    client_id=client_id
)
```

This will open a browser for the user to sign in.

---

## Verification Checklist

Before running your application, verify:

- [ ] App registration created
- [ ] Client ID saved to `.env`
- [ ] Tenant ID saved to `.env`
- [ ] Client secret created and saved to `.env`
- [ ] API permissions added (Mail.Read, Mail.ReadWrite)
- [ ] Admin consent granted (green checkmarks visible)
- [ ] User email address configured in `.env`
- [ ] User mailbox exists and is accessible
- [ ] Test connection successful (`python mail_agent.py`)

---

## Additional Resources

- [Microsoft Graph API Documentation](https://learn.microsoft.com/graph/auth-v2-service)
- [App-only Authentication](https://learn.microsoft.com/graph/auth-v2-service)
- [Mail API Reference](https://learn.microsoft.com/graph/api/resources/mail-api-overview)
- [Application Access Policies](https://learn.microsoft.com/graph/auth-limit-mailbox-access)

---

## Next Steps

Once your app registration is configured:

1. **Test the connection**: `python mail_agent.py`
2. **Test classification**: `python classifier_agent.py`
3. **Run full pipeline**: `python main.py --max-emails 1`
4. **Deploy to production**: Consider using Azure Key Vault for secrets

---

**Need Help?**

If you encounter issues:
1. Check the Azure Portal → **App registrations** → **Your app** → **Overview** for status
2. Review **Sign-in logs** in **Enterprise applications**
3. Verify all GUIDs in `.env` match exactly with Azure Portal
4. Ensure no trailing spaces in `.env` values
