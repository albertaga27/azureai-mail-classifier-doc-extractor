# 🧪 Local File Processing Mode - Quick Start Guide

> Archived CLI guide. Commands below assume this directory as the working directory.
> For the supported synthetic FNOL workflow, use the [current quickstart](../src/backend/README.md).

## Overview

The `--skip-mailbox` parameter allows you to test the Mail Document Classifier without connecting to Office 365. This is useful for:

- **Testing** when you can't access the mailbox (e.g., Conditional Access issues)
- **Development** without needing Office 365 credentials
- **Demos** using local sample files
- **Troubleshooting** classification and extraction separately

---

## 🚀 Quick Start

### Basic Usage

```bash
python main.py --skip-mailbox
```

The program will prompt you for:
1. Email subject
2. Email body (press Enter twice when done)
3. Sender email (optional)
4. Attachment file paths (relative to current folder)

### Example Session

```bash
$ python main.py --skip-mailbox

================================================================================
LOCAL FILE PROCESSING MODE
================================================================================

Please provide email information:
--------------------------------------------------------------------------------

📧 Email Subject: Invoice for October Services

📝 Email Body (press Enter twice when done):
Please find attached the invoice for services rendered in October 2024.
Payment is due within 30 days.


👤 From Email (optional, press Enter to skip): accounting@synthetic.invalid

📎 Attachment File Paths (relative to current folder)
   Enter one path per line, press Enter on empty line when done:
   Attachment 1 (or press Enter to finish): sample_invoice.txt
   ✅ Added: sample_invoice.txt (1234 bytes)
   Attachment 2 (or press Enter to finish): 

--------------------------------------------------------------------------------
📋 Email Summary:
   Subject: Invoice for October Services
   From: accounting@synthetic.invalid
   Body: 95 characters
   Attachments: 1
      - sample_invoice.txt (1234 bytes)
--------------------------------------------------------------------------------

✅ Proceed with this email? (y/n): y
```

---

## 📁 Sample Files Provided

### `sample_invoice.txt`
A sample invoice document for testing classification.

**To test with this file:**

```bash
python main.py --skip-mailbox
```

Then enter:
- Subject: `Invoice #12345`
- Body: `Please find attached invoice for services.`
- Attachment: `sample_invoice.txt`

---

## 🎯 Command Options

### Skip Document Extraction

If you only want to test classification:

```bash
python main.py --skip-mailbox --no-extract
```

### Don't Save Results

For quick testing without saving files:

```bash
python main.py --skip-mailbox --no-save
```

---

## 📂 File Path Examples

### Relative Paths (Recommended)

```bash
sample_invoice.txt
documents/contract.pdf
../shared/report.docx
```

### Absolute Paths

```bash
/home/user/documents/invoice.pdf
/tmp/test_file.txt
```

### Multiple Attachments

```bash
   Attachment 1: sample_invoice.txt
   Attachment 2: documents/contract.pdf
   Attachment 3: reports/q3_report.xlsx
   Attachment 4: (press Enter to finish)
```

---

## ✅ What Gets Processed

### Step 1: Classification
- ✅ Subject analyzed
- ✅ Body content analyzed
- ✅ Attachment filenames considered
- ✅ Category assigned with confidence score

### Step 2: Document Extraction (if enabled)
- ⚠️ **Note**: Local file extraction is limited
- Files are recognized but not sent to Document Intelligence
- Use actual blob storage URLs for full extraction

---

## 🔧 Troubleshooting

### File Not Found

```
⚠️  File not found: invoice.pdf
Try again? (y/n):
```

**Solution**: Check the file path and current directory

```bash
pwd  # See current directory
ls   # List files in current directory
```

### Path is Not a File

```
⚠️  Path is not a file: documents
```

**Solution**: Provide the full filename, not just a directory

### Error Reading File

```
❌ Error reading file: Permission denied
```

**Solution**: Check file permissions

```bash
chmod +r sample_invoice.txt
```

---

## 📊 Output

### Console Output

```
================================================================================
PROCESSING LOCAL EMAIL DATA
================================================================================

--------------------------------------------------------------------------------
STEP 1: CLASSIFIER AGENT - Classifying email
--------------------------------------------------------------------------------

🔍 Classifying email: Invoice for October Services

   ✅ Classification: Invoice (confidence: 95%)

✅ Classification complete:
   Category: Invoice
   Confidence: 95%
   Reasoning: Email contains invoice number and payment terms

--------------------------------------------------------------------------------
STEP 2: DOCUMENT EXTRACTOR AGENT - Extracting documents
--------------------------------------------------------------------------------

   📄 Processing: sample_invoice.txt
      Note: Local file processing

✅ Document processing complete

================================================================================
LOCAL PROCESSING SUMMARY
================================================================================
Duration: 2.45 seconds
Classification: Invoice
Confidence: 95%
Documents processed: 1
================================================================================

💾 Results saved to: results/local_processing_20251027_143022.json

✅ Local processing complete!
```

### Results File

Saved to `results/local_processing_TIMESTAMP.json`:

```json
{
  "start_time": "2025-10-27 14:30:22",
  "end_time": "2025-10-27 14:30:25",
  "duration_seconds": 2.45,
  "mode": "local_file_processing",
  "emails_processed": 1,
  "emails_classified": 1,
  "documents_extracted": 1,
  "results": [
    {
      "email_id": "local-20251027143022",
      "email_subject": "Invoice for October Services",
      "email_from": "accounting@synthetic.invalid",
      "classification": {
        "category": "Invoice",
        "confidence": 95,
        "reasoning": "Email contains invoice number and payment terms",
        "keywords": ["invoice", "payment", "due"]
      },
      "extractions": [...]
    }
  ]
}
```

---

## 💡 Use Cases

### 1. Test Classification Logic

```bash
# Test different email types
python main.py --skip-mailbox --no-extract

# Subject: "Employment Contract for John Doe"
# Expected: Category = "Contract"

# Subject: "Q3 Financial Report"
# Expected: Category = "Report"

# Subject: "Help with login issues"
# Expected: Category = "Support Ticket"
```

### 2. Demo the System

```bash
# Show the classification capability without Office 365
python main.py --skip-mailbox
```

### 3. Develop Classification Categories

```bash
# Test new category configurations
# Edit .env: CLASSIFICATION_LABELS="..."
python main.py --skip-mailbox
```

### 4. Bypass Conditional Access

```bash
# When you have CA issues but want to test agents
python main.py --skip-mailbox
```

---

## ⚙️ Configuration

### Classification Labels

Edit `.env` to customize categories:

```bash
CLASSIFICATION_LABELS="Invoice,Contract,Report,Support Ticket,HR Document,Legal,Marketing"
```

### Test Different Models

Edit `.env` to use different AI models:

```bash
MODEL_DEPLOYMENT_NAME="gpt-4"
```

---

## 🔄 Workflow Comparison

### With Mailbox (Normal Mode)
```
Office 365 → Mail Agent → Classifier → Extractor → Results
```

### Without Mailbox (Skip Mode)
```
User Input → Classifier → Extractor → Results
```

---

## 🎓 Learning Points

This mode helps you understand:
1. How email data flows through the system
2. How classification works based on content
3. How the agents process information
4. The structure of input/output data

---

## 📞 Next Steps

Once you've tested locally:

1. **Historical reference unavailable** - `QUICKFIX_CONDITIONAL_ACCESS.md` was not included in this repository.
2. **Connect to Office 365** - Remove `--skip-mailbox` flag
3. **Enable Full Extraction** - Use blob storage with Document Intelligence

---

## ✨ Pro Tips

1. **Create Test Files**: Build a library of sample documents for different categories
2. **Batch Testing**: Use scripts to test multiple scenarios
3. **Validate Categories**: Ensure your classification labels match your use cases
4. **Compare Results**: Test same email with/without mailbox to verify consistency

---

**Happy Testing! 🚀**
