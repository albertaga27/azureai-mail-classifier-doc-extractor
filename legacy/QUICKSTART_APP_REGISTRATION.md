# Quick Start: Azure App Registration for Office 365 Access

> Archived demo instructions, not current FNOL onboarding.
> Use the [current infrastructure setup](../infra/README.md) instead.

## 🎯 Goal
Enable your Python application to read emails from Office 365 mailboxes using Microsoft Graph API.

---

## ⚡ 5-Minute Setup

### 1️⃣ Create App Registration (2 minutes)

**Azure Portal** → **Microsoft Entra ID** → **App registrations** → **+ New registration**

```
Name: Mail Document Classifier
Account type: Single tenant
Redirect URI: (leave blank)
```

**Click Register** ✅

**📝 Copy these values:**
- Application (client) ID → `MICROSOFT_CLIENT_ID`
- Directory (tenant) ID → `MICROSOFT_TENANT_ID`

---

### 2️⃣ Create Client Secret (1 minute)

**Certificates & secrets** → **+ New client secret**

```
Description: Mail Classifier Secret
Expires: 6 months
```

**Click Add** ✅

**⚠️ COPY THE SECRET VALUE NOW** → `MICROSOFT_CLIENT_SECRET`

---

### 3️⃣ Add Permissions (1 minute)

**API permissions** → **+ Add a permission** → **Microsoft Graph** → **Application permissions**

Search and add:
- ✅ `Mail.Read`
- ✅ `Mail.ReadWrite`

**Click Add permissions** ✅

---

### 4️⃣ Grant Admin Consent (30 seconds)

**API permissions** → **Grant admin consent for [Your Org]** → **Yes**

**Verify green checkmarks** ✅

---

### 5️⃣ Update .env File (30 seconds)

```bash
MICROSOFT_TENANT_ID="paste-tenant-id-here"
MICROSOFT_CLIENT_ID="paste-client-id-here"
MICROSOFT_CLIENT_SECRET="paste-secret-here"
OFFICE365_USER_EMAIL="user@synthetic.invalid"
```

---

## ✅ Test Connection

```bash
# From the repository root:
cd legacy
python mail_agent.py
```

**Expected Output:**
```
✅ Mail Agent initialized
   User: user@synthetic.invalid
   Container: email-attachments
📧 Fetching emails from user@synthetic.invalid...
```

---

## 🔒 Security Tip: Restrict to Specific Mailboxes

By default, your app can access **all mailboxes**. To restrict:

```powershell
# PowerShell - Exchange Online
Connect-ExchangeOnline

New-DistributionGroup -Name "MailClassifierAccess" -Type Security
Add-DistributionGroupMember -Identity "MailClassifierAccess" -Member "user@synthetic.invalid"

New-ApplicationAccessPolicy `
  -AppId "your-client-id" `
  -PolicyScopeGroupId "MailClassifierAccess" `
  -AccessRight RestrictAccess
```

---

## 🆘 Troubleshooting

| Error | Solution |
|-------|----------|
| "Insufficient privileges" | Grant admin consent (Step 4) |
| "Invalid client secret" | Create new secret, update .env |
| "Access denied" | Check permissions are **Application** (not Delegated) |
| "Tenant does not exist" | Verify MICROSOFT_TENANT_ID matches Azure Portal |

---

## 📖 Full Documentation

For detailed instructions, security best practices, and advanced configuration:

👉 **[AZURE_APP_REGISTRATION_GUIDE.md](AZURE_APP_REGISTRATION_GUIDE.md)**

---

## 🎓 Key Concepts

**Application Permissions** = App runs without user sign-in (daemon/service)  
**Delegated Permissions** = User must sign in (interactive apps)

For this mail processing solution, we use **Application Permissions**.

---

## 🚀 Next Steps

1. ✅ Complete app registration setup
2. ✅ Test connection with `python mail_agent.py`
3. ✅ Configure Azure Blob Storage and Document Intelligence
4. ✅ Run full pipeline: `python main.py --max-emails 1`

---

**Questions?** See the full guide: [AZURE_APP_REGISTRATION_GUIDE.md](AZURE_APP_REGISTRATION_GUIDE.md)
