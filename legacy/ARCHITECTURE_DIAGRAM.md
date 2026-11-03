# 🏗️ Architecture Diagram - Mail Document Classifier v2.0

> Archived original demo architecture, not the current FNOL backend.
> See the [current architecture](../Architecture/email-intake-target-architecture.svg).

## Overview

The system now supports **TWO PROCESSING MODES**:
1. **Office 365 Mode** - Full pipeline with mailbox integration
2. **Local File Mode** (NEW!) - Testing without Office 365

---

## Complete System Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         MAIL DOCUMENT CLASSIFIER                         │
│                         Multi-Agent System v2.0                          │
└─────────────────────────────────────────────────────────────────────────┘

                            ┌──────────────┐
                            │   main.py    │
                            │  (CLI Entry) │
                            └──────┬───────┘
                                   │
                    ┌──────────────┴──────────────┐
                    │   Command Line Arguments     │
                    └──────────────┬──────────────┘
                                   │
              ┌────────────────────┼────────────────────┐
              │                    │                    │
              ▼                    ▼                    ▼
    ┌─────────────────┐  ┌─────────────────┐  ┌──────────────┐
    │  --continuous   │  │  --skip-mailbox │  │   default    │
    │   (Monitor)     │  │  (Local Files)  │  │ (One-time)   │
    └─────────────────┘  └─────────────────┘  └──────────────┘
              │                    │                    │
              │                    │                    │
              └────────────────────┼────────────────────┘
                                   │
                                   ▼
                          ┌────────────────┐
                          │  run_once()    │
                          │   dispatcher   │
                          └────────┬───────┘
                                   │
                    ┌──────────────┴──────────────┐
                    │  skip_mailbox parameter?    │
                    └──────────────┬──────────────┘
                                   │
              ┌────────────────────┴────────────────────┐
              │                                         │
              ▼                                         ▼
    ┌─────────────────┐                      ┌─────────────────────┐
    │  OFFICE 365     │                      │  LOCAL FILE MODE    │
    │  PROCESSING     │                      │  (NEW!)             │
    └─────────────────┘                      └─────────────────────┘
```

---

## Mode 1: Office 365 Processing (Original)

```
┌──────────────────────────────────────────────────────────────────────┐
│                        OFFICE 365 MODE                                │
└──────────────────────────────────────────────────────────────────────┘

    ┌─────────────────┐
    │  Office 365     │
    │  Mailbox        │
    │  (via Graph)    │
    └────────┬────────┘
             │ fetch_new_emails()
             ▼
    ┌─────────────────┐
    │  AGENT 1:       │
    │  Mail Agent     │
    ├─────────────────┤
    │ - Fetch emails  │
    │ - Get attachmts │
    │ - Save to blob  │
    │ - Mark as read  │
    └────────┬────────┘
             │ email_data[]
             │
             ▼
    ┌─────────────────┐
    │  Orchestrator   │
    ├─────────────────┤
    │ - Coordinate    │
    │ - Error handle  │
    │ - Save results  │
    └────────┬────────┘
             │
             ├──────────────┬──────────────┐
             ▼              ▼              ▼
    ┌─────────────┐ ┌──────────────┐ ┌──────────────┐
    │  For each   │ │  AGENT 2:    │ │  AGENT 3:    │
    │  email...   │ │  Classifier  │ │  Extractor   │
    └─────────────┘ └──────────────┘ └──────────────┘
                            │              │
                            ▼              ▼
                    ┌──────────────┐ ┌──────────────┐
                    │ Azure AI     │ │ Document     │
                    │ Agents       │ │ Intelligence │
                    └──────────────┘ └──────────────┘
                            │              │
                            └──────┬───────┘
                                   ▼
                          ┌────────────────┐
                          │  Results JSON  │
                          │  + Markdown    │
                          └────────────────┘
```

---

## Mode 2: Local File Processing (NEW!)

```
┌──────────────────────────────────────────────────────────────────────┐
│                        LOCAL FILE MODE (NEW!)                         │
└──────────────────────────────────────────────────────────────────────┘

    ┌─────────────────────────────────────────────────────────────┐
    │  create_local_email_data()                                  │
    │  Interactive Prompts                                        │
    └─────────────────────────────────────────────────────────────┘
             │
             ├─ 📧 Prompt: Email Subject
             ├─ 📝 Prompt: Email Body (multi-line)
             ├─ 👤 Prompt: From Email (optional)
             └─ 📎 Prompt: Attachment Paths
                    │
                    ├─ Attachment 1: path/to/file1.txt
                    │   ├─ ✅ Validate: exists?
                    │   ├─ ✅ Validate: is file?
                    │   ├─ 📊 Report: size
                    │   └─ 🔍 Detect: MIME type
                    │
                    ├─ Attachment 2: path/to/file2.pdf
                    │   └─ [same validation]
                    │
                    └─ [Enter] to finish
             │
             ├─ 📋 Display summary
             └─ ✅ Confirm: Proceed? (y/n)
                    │
                    ▼
    ┌─────────────────────────────────────────┐
    │  Created email_data structure:          │
    │  {                                       │
    │    "id": "local-TIMESTAMP",              │
    │    "subject": "...",                     │
    │    "body": "...",                        │
    │    "from": "...",                        │
    │    "attachments": [                      │
    │      {                                   │
    │        "filename": "...",                │
    │        "content": bytes,                 │
    │        "content_type": "..."             │
    │      }                                   │
    │    ]                                     │
    │  }                                       │
    └─────────────────┬───────────────────────┘
                      │
                      ▼
            ┌─────────────────┐
            │  Orchestrator   │
            │  (SKIP Mail     │
            │   Agent)        │
            └────────┬────────┘
                     │
                     ├──────────────┬──────────────┐
                     ▼              ▼              ▼
            ┌─────────────┐ ┌──────────────┐ ┌──────────────┐
            │  Process    │ │  AGENT 2:    │ │  AGENT 3:    │
            │  local data │ │  Classifier  │ │  Extractor   │
            └─────────────┘ └──────────────┘ └──────────────┘
                                    │              │
                                    ▼              ▼
                            ┌──────────────┐ ┌──────────────┐
                            │ Azure AI     │ │ Document     │
                            │ Agents       │ │ Intelligence │
                            └──────────────┘ └──────────────┘
                                    │              │
                                    └──────┬───────┘
                                           ▼
                                  ┌────────────────┐
                                  │  Results JSON  │
                                  │  (local mode)  │
                                  └────────────────┘
```

---

## Data Flow Comparison

### Office 365 Mode
```
Office 365 Mailbox
    ↓ (Graph API)
Mail Agent
    ↓ (email_data + blob URLs)
Orchestrator
    ↓ (email_data)
Classifier Agent
    ↓ (classification)
Extractor Agent
    ↓ (extracted content)
Results JSON + Markdown Files
```

### Local File Mode
```
User Input (Interactive)
    ↓ (prompts)
create_local_email_data()
    ↓ (validated email_data)
Orchestrator (skip Mail Agent)
    ↓ (email_data)
Classifier Agent
    ↓ (classification)
Extractor Agent
    ↓ (extracted content)
Results JSON + Markdown Files
```

---

## Agent Pipeline Detail

```
┌────────────────────────────────────────────────────────────────────┐
│                    SEQUENTIAL AGENT PIPELINE                        │
└────────────────────────────────────────────────────────────────────┘

╔════════════════════════════════════════════════════════════════════╗
║  AGENT 1: MAIL AGENT (Optional - skipped in local mode)           ║
╠════════════════════════════════════════════════════════════════════╣
║                                                                    ║
║  Input:  None (or mailbox configuration)                          ║
║  Output: List of email dictionaries                               ║
║                                                                    ║
║  Process:                                                          ║
║  1. Connect to Office 365 via Microsoft Graph API                 ║
║  2. Query mailbox for new/unread emails                           ║
║  3. Download attachments                                           ║
║  4. Upload attachments to Azure Blob Storage                       ║
║  5. Create email_data structure with blob URLs                     ║
║  6. Mark emails as read                                            ║
║                                                                    ║
║  Dependencies:                                                     ║
║  - Microsoft Graph API (msgraph-sdk)                               ║
║  - Azure Blob Storage (azure-storage-blob)                         ║
║  - Service Principal credentials                                   ║
║                                                                    ║
╚════════════════════════════════════════════════════════════════════╝
                                ↓
╔════════════════════════════════════════════════════════════════════╗
║  AGENT 2: CLASSIFIER AGENT (Always runs)                          ║
╠════════════════════════════════════════════════════════════════════╣
║                                                                    ║
║  Input:  email_data {subject, body, from, attachments}            ║
║  Output: classification {category, confidence, reasoning}          ║
║                                                                    ║
║  Process:                                                          ║
║  1. Create Azure AI Agent (if not exists)                          ║
║  2. Create thread for conversation                                 ║
║  3. Send classification prompt with email content                  ║
║  4. Wait for agent response                                        ║
║  5. Parse classification result                                    ║
║  6. Extract category, confidence, reasoning                        ║
║                                                                    ║
║  Dependencies:                                                     ║
║  - Azure AI Agents SDK (azure-ai-agents)                           ║
║  - Azure AI Foundry project endpoint                               ║
║  - Model deployment (GPT-4, etc.)                                  ║
║                                                                    ║
╚════════════════════════════════════════════════════════════════════╝
                                ↓
╔════════════════════════════════════════════════════════════════════╗
║  AGENT 3: EXTRACTOR AGENT (Optional - can be skipped)             ║
╠════════════════════════════════════════════════════════════════════╣
║                                                                    ║
║  Input:  attachments [{filename, url/content, type}]              ║
║  Output: extracted_content [{filename, markdown, success}]         ║
║                                                                    ║
║  Process:                                                          ║
║  1. For each attachment:                                           ║
║     a. Get document from URL or content                            ║
║     b. Send to Azure Document Intelligence                         ║
║     c. Wait for analysis completion                                ║
║     d. Extract markdown content                                    ║
║     e. Save to file                                                ║
║                                                                    ║
║  Dependencies:                                                     ║
║  - Azure Document Intelligence (azure-ai-documentintelligence)     ║
║  - Document Intelligence endpoint + key                            ║
║                                                                    ║
╚════════════════════════════════════════════════════════════════════╝
                                ↓
                       ┌────────────────┐
                       │  ORCHESTRATOR  │
                       │  Save Results  │
                       └────────────────┘
                                ↓
                  ┌─────────────┴─────────────┐
                  ▼                           ▼
        ┌──────────────────┐        ┌──────────────────┐
        │  results/        │        │  extracted_docs/ │
        │  *_processing_   │        │  *.md            │
        │  *.json          │        │                  │
        └──────────────────┘        └──────────────────┘
```

---

## Component Interaction Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│                     COMPONENT INTERACTIONS                           │
└─────────────────────────────────────────────────────────────────────┘

   ┌──────────────┐
   │   USER       │
   └──────┬───────┘
          │ commands
          ▼
   ┌──────────────┐
   │   main.py    │◄──────────────┐
   │   (CLI)      │               │
   └──────┬───────┘               │
          │ calls                 │
          ▼                       │
   ┌──────────────┐               │
   │ orchestrator │               │
   │   .py        │               │
   └──────┬───────┘               │
          │ manages               │
          ▼                       │
   ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
   │ mail_agent   │  │ classifier   │  │ extractor    │
   │   .py        │  │ _agent.py    │  │ _agent.py    │
   └──────┬───────┘  └──────┬───────┘  └──────┬───────┘
          │                 │                 │
          │ calls Azure     │ calls Azure     │ calls Azure
          ▼                 ▼                 ▼
   ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
   │ Microsoft    │  │ Azure AI     │  │ Document     │
   │ Graph API    │  │ Agents       │  │ Intelligence │
   └──────┬───────┘  └──────┬───────┘  └──────┬───────┘
          │                 │                 │
          │                 └────────┬────────┘
          │                          │
          ▼                          ▼
   ┌──────────────┐          ┌──────────────┐
   │ Office 365   │          │ Azure AI     │
   │ Mailbox      │          │ Services     │
   └──────────────┘          └──────────────┘
          │                          │
          └──────────┬───────────────┘
                     │ results
                     ▼
             ┌───────────────┐
             │  results/     │
             │  JSON files   │
             └───────────────┘
```

```
┌─────────────────────────────────────────────────────────────────────┐
│                    ENVIRONMENT DEPENDENCIES                          │
└─────────────────────────────────────────────────────────────────────┘

Office 365 Mode Requirements:
┌────────────────────────────────────┐
│ Microsoft Entra ID                 │
│  ├─ Tenant ID                      │
│  ├─ Client ID                      │
│  └─ Client Secret                  │
└────────────────────────────────────┘
               │
               ▼
┌────────────────────────────────────┐
│ Microsoft Graph API                │
│  ├─ Mail.Read permission           │
│  └─ Mail.ReadWrite permission      │
└────────────────────────────────────┘
               │
               ▼
┌────────────────────────────────────┐
│ Azure Blob Storage                 │
│  ├─ Connection string              │
│  └─ Container name                 │
└────────────────────────────────────┘

Both Modes Require:
┌────────────────────────────────────┐
│ Azure AI Foundry                   │
│  ├─ Project endpoint               │
│  └─ Model deployment name          │
└────────────────────────────────────┘
               │
               ▼
┌────────────────────────────────────┐
│ Azure Document Intelligence        │
│  ├─ Endpoint URL                   │
│  └─ API key                        │
└────────────────────────────────────┘

Local Mode Only Requires:
┌────────────────────────────────────┐
│ Minimal Dependencies (NEW!)        │
│  ├─ Azure AI Foundry only          │
│  └─ Optional: Document Intelligence│
└────────────────────────────────────┘
```

## Version History

### v2.0 (Current) - October 2024
- ✅ Added local file processing mode
- ✅ Interactive CLI prompts
- ✅ File validation system
- ✅ 6 new documentation files
- ✅ 50+ usage examples

### v1.0 - October 2024
- ✅ Multi-agent system
- ✅ Office 365 integration
- ✅ Classification agent
- ✅ Extraction agent
- ✅ Basic documentation

---

**Architecture Version:** 2.0  
**Last Updated:** October 2024  
**Status:** Production Ready ✅
