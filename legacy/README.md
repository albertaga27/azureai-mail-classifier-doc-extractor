# Archived Mail Document Classifier Demo

The original polling pipeline, CLI and Streamlit demo are retained here for reference.
They are obsolete for the current FNOL solution, are not imported by its backend or
review client, and are not deployed with it. Sample parties, account identifiers and
contacts are explicitly synthetic; contact domains use reserved `.invalid` addresses.
Public securities mentioned in the statement are illustrative, not customer holdings.

Use the [current repository overview](../README.md),
[FNOL quickstart](../src/backend/README.md) and [infrastructure setup](../infra/README.md)
for active development. The archived dependencies and environment template in this
directory are **not** the current application's configuration.

The historical documentation below is not maintained and may describe outdated Azure
services, broad permissions or troubleshooting practices. Do not use it as current
deployment/security guidance. Legacy commands assume `legacy/` as their working
directory and a separately configured environment; they can call live services and
change mailbox read flags. Archiving does not run them.

The root private `.env`, virtual environments and existing result files were left
untouched. The root `.streamlit` configuration remains shared by the current review UI.

---

## Original demo documentation

A sophisticated Python-based solution that uses **Azure AI Agents** to automatically process emails from Office 365, classify them into categories, and extract structured content from attachments.

## 🏗️ Architecture

This solution implements a **sequential multi-agent pipeline** with three specialized agents:

```
┌─────────────────┐      ┌──────────────────┐      ┌─────────────────────┐
│   Mail Agent    │  →   │ Classifier Agent │  →   │ Extractor Agent     │
├─────────────────┤      ├──────────────────┤      ├─────────────────────┤
│ - Office 365    │      │ - Azure AI       │      │ - Document          │
│   Integration   │      │   Agents         │      │   Intelligence      │
│ - Fetch emails  │      │ - Email          │      │ - Markdown          │
│ - Save to Blob  │      │   classification │      │   extraction        │
└─────────────────┘      └──────────────────┘      └─────────────────────┘
```

### Agent Responsibilities

#### 1. **Mail Agent** (`mail_agent.py`)
- Connects to Office 365 mailbox using **Microsoft Graph API**
- Retrieves emails with attachments
- Saves attachments to **Azure Blob Storage**
- Marks processed emails as read

#### 2. **Classifier Agent** (`classifier_agent.py`)
- Uses **Azure AI Agents** (without external frameworks)
- Classifies emails based on:
  - Email subject
  - Email body content
  - Attachment names
- Assigns emails to predefined categories (configurable via `.env`)
- Provides confidence scores and reasoning

#### 3. **Document Extractor Agent** (`extractor_agent.py`)
- Uses **Azure Document Intelligence**
- Extracts markdown from various document formats:
  - PDF, DOCX, XLSX, PPTX
  - Images (JPG, PNG, TIFF)
  - HTML, TXT
- Provides structured markdown output

#### 4. **Orchestrator** (`orchestrator.py`)
- Coordinates sequential agent invocation
- Manages data flow between agents
- Provides error handling and logging
- Saves processing results

## 🚀 Features

- ✅ **Pure Azure AI Agents** - No external agent frameworks required
- ✅ **Office 365 Integration** - Direct mailbox access via Microsoft Graph API
- ✅ **Automatic Classification** - AI-powered email categorization
- ✅ **Document Extraction** - Extract text content from attachments
- ✅ **Blob Storage Integration** - Persistent attachment storage
- ✅ **Continuous Monitoring** - Optional polling mode for new emails
- ✅ **Configurable Categories** - Define your own classification labels
- ✅ **CLI Interface** - Easy command-line operation

## 📋 Prerequisites

### Azure Resources

1. **Azure AI OpenAI**
   - endpoint URL, KEY
   - Model deployment (e.g., GPT-4o)

2. **Microsoft Entra ID App Registration**
   - Client ID, Client Secret, Tenant ID
   - Permissions: `Mail.Read`, `Mail.ReadWrite`
   - 📖 **See detailed setup guide**: [AZURE_APP_REGISTRATION_GUIDE.md](AZURE_APP_REGISTRATION_GUIDE.md)

3. **Azure Storage Account**
   - Container for email attachments
   - Connection string or managed identity

4. **Azure Document Intelligence**
   - Endpoint URL
   - API key or managed identity

5. **Office 365 Mailbox**
   - User email address
   - Mailbox folder ID (optional, defaults to inbox)

## 🔧 Installation

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Edit the `.env` file with your Azure credentials:

```bash
# Azure OpenAI
AZURE_OPENAI_ENDPOINT="https://your-resource.openai.azure.com/"
AZURE_OPENAI_DEPLOYMENT_NAME="gpt-4.1-mini"
AZURE_OPENAI_API_KEY="your-api-key-here"

# Microsoft Graph API
MICROSOFT_TENANT_ID="your-tenant-id"
MICROSOFT_CLIENT_ID="your-client-id"
MICROSOFT_CLIENT_SECRET="your-client-secret"
OFFICE365_USER_EMAIL="user@synthetic.invalid"

# Azure Storage
AZURE_STORAGE_CONNECTION_STRING="DefaultEndpointsProtocol=https;AccountName=..."
# or just the name to use Azure Managed Identity (comment the connection string one in this case)
AZURE_STORAGE_ACCOUNT_NAME="youraccountname"
AZURE_STORAGE_CONTAINER_NAME="email-attachments"

# Azure Document Intelligence
AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT="https://your-resource.cognitiveservices.azure.com/"
AZURE_DOCUMENT_INTELLIGENCE_KEY="your-key"

# Classification Labels (customize as needed)
CLASSIFICATION_LABELS="Corporate Actions,Dividend Notice,Account Statement,Trade Confirmation,Client Communication"
```

## 📖 Usage

### One-Time Processing

Process up to 10 unread emails:

```bash
python main.py
```

Process specific number of emails:

```bash
python main.py --max-emails 5
```

Process all emails (including read ones):

```bash
python main.py --all
```

Skip document extraction:

```bash
python main.py --no-extract
```

### Continuous Monitoring Mode

Monitor mailbox and process new emails automatically:

```bash
python main.py --continuous
```

With custom polling interval (set in `.env`):

```bash
# In .env file:
EMAIL_POLL_INTERVAL=120  # Check every 2 minutes
```

### Local File Processing Mode (Without Office 365)

Test the classification and extraction agents without connecting to Office 365:

```bash
python main.py --skip-mailbox
```

This mode is useful for:
- Testing when you can't access the mailbox (e.g., Conditional Access issues)
- Development without needing Office 365 credentials
- Demos using local sample files

The program will interactively prompt you for:
1. Email subject
2. Email body (multi-line input)
3. Sender email address
4. Attachment file paths (with validation)

**See complete guide**: [LOCAL_FILE_PROCESSING.md](LOCAL_FILE_PROCESSING.md) 📖

**Quick example**:
```bash
python main.py --skip-mailbox

# When prompted:
# Subject: Invoice #12345
# Body: Please find attached the invoice...
# From: accounting@synthetic.invalid
# Attachment 1: sample_invoice.txt
```

### Command-Line Options

```
Options:
  -h, --help            Show help message
  -c, --continuous      Run in continuous monitoring mode
  -m, --max-emails N    Maximum emails to process per batch (default: 10)
  -a, --all             Process all emails (including read ones)
  --skip-mailbox        Process local files instead of fetching from mailbox
  --no-extract          Skip document extraction
  --no-save             Don't save results to files
```

## 📊 Output and formats

```
container/
  email_20241103_120000_abc123/
    email_metadata.json          # Email details (from, subject, body, timestamp)
    attachments/                 # Original attachments
      document1.pdf
      statement.xlsx
      report.docx
    output/                      # Processing results
      processing_result.json     # Classification and extraction results
  
  email_20241103_121500_def456/
    email_metadata.json
    attachments/
      ...
    output/
      processing_result.json
```


## 🎯 Customization

### Changing Email Filtering

Modify in `mail_agent.py`:

```python
# Only fetch emails from specific sender
query_params.filter = "from/emailAddress/address eq 'specific@synthetic.invalid'"

# Only fetch emails with specific subject keywords
query_params.filter = "contains(subject, 'important')"
```

### Custom Document Processing

Extend `extractor_agent.py` to add custom post-processing:

```python
def custom_markdown_processing(markdown_content: str) -> str:
    # Add your custom processing logic
    processed = markdown_content.upper()  # Example
    return processed
```

## 📁 Project Structure

```
mail-doc-classifier/
├── .env                              # Environment configuration
├── requirements.txt                  # Python dependencies
├── main.py                           # Main entry point with CLI
├── orchestrator.py                   # Multi-agent orchestration
├── mail_agent.py                     # Office 365 email fetching
├── classifier_agent.py               # Email classification agent
├── extractor_agent.py                # Document extraction agent
├── diagnose_auth.py                  # Authentication diagnostic tool
├── README.md                         # This file
├── LOCAL_FILE_PROCESSING.md          # 🆕 Guide for local file testing
├── AZURE_APP_REGISTRATION_GUIDE.md   # Office 365 setup guide
├── results/                          # Processing results (created automatically)
│   ├── email_processing_*.json
│   └── local_processing_*.json       # 🆕 Results from local mode
└── extracted_documents/              # Extracted markdown files (created automatically)
    └── *.md
```

## Streamlit Application - Mail Document Classifier

This is a web-based interface for the Mail Document Classifier Multi-Agent System. It provides an intuitive UI for simulating email sending with attachments and viewing processed results.

### 📨 New Email Page
- **Send simulated emails** with attachments
- **Input fields:**
  - From: Sender email address
  - Subject: Email subject line
  - Body: Email content (text area)
  - Attachments: Multi-file upload component
- **Process immediately**: Option to process email right after sending
- **Real-time feedback**: View processing results instantly

### 📊 Dashboard
- **Email listing table** with all processed emails
- **Summary metrics:**
  - Total emails
  - Processed count
  - Pending count
  - Total attachments
- **Category breakdown**: Visual distribution of email categories
- **Filtering**: Filter by status (All/Processed/Pending)
- **Expandable email details**: View full email content and results
- **Manual processing**: Process pending emails on-demand

### ⚙️ Settings
- **Configuration overview**: View Azure and Microsoft Graph settings
- **About section**: Information about the multi-agent system



## 🐛 Troubleshooting

### Authentication Errors

### Microsoft Graph API Errors

**Problem**: `Missing Microsoft Graph API credentials`

**Solution**: 
1. Create App Registration in Azure Portal
2. Add API permissions: `Mail.Read`, `Mail.ReadWrite`
3. Grant admin consent
4. Update `.env` with Client ID, Secret, and Tenant ID

### Conditional Access Blocked (AADSTS53003)

**Problem**: `Access has been blocked by Conditional Access policies`

**Solution**: 
1. **Run diagnostic**: `python3 diagnose_auth.py`
2. **Historical reference unavailable**: `TROUBLESHOOTING_CONDITIONAL_ACCESS.md` was not included in this repository.
3. **Quick fix**: Exempt your app from CA policies in Azure Portal
4. **Alternative**: Add your IP as a trusted location

### Document Extraction Fails

**Problem**: `Document analysis failed`

**Solution**:
1. Verify Document Intelligence endpoint and key
2. Check if document format is supported
3. Ensure blob URLs are accessible (use SAS tokens if needed)

## 🔄 Migration from Logic Apps

This solution replaces the Logic App workflow with:

| Logic App Component | Python Equivalent |
|---------------------|-------------------|
| Office 365 Connector | Microsoft Graph API (`msgraph-sdk`) |
| "When email arrives" trigger | Polling loop in continuous mode |
| Blob Storage connector | Azure SDK (`azure-storage-blob`) |
| Condition actions | Python if/else logic |
| For each loop | Python for loop |


### 🌐 External Resources
- [Azure AI Agents Documentation](https://learn.microsoft.com/azure/ai-services/agents/)
- [Microsoft Graph API](https://learn.microsoft.com/graph/)
- [Azure Document Intelligence](https://learn.microsoft.com/azure/ai-services/document-intelligence/)
- [Azure Blob Storage SDK](https://learn.microsoft.com/python/api/azure-storage-blob/)

---

## 📝 License

MIT

## 🤝 Contributing

For issues or improvements, please follow standard contribution guidelines.

---

**Built with Azure AI Agents** 🤖 | **Powered by Azure** ☁️
