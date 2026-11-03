"""
Streamlit Application - Mail Document Classifier Multi-Agent System
Provides a web UI for simulating email sending and viewing processed results.
"""

import os
import sys
import asyncio
import streamlit as st
import json
from datetime import datetime
from typing import Dict, Any, List, Optional
from pathlib import Path
import uuid
import base64
from dotenv import load_dotenv

from azure.storage.blob import BlobServiceClient, ContainerClient, ContentSettings
from azure.identity import DefaultAzureCredential
from orchestrator import MailDocumentOrchestrator

# Load environment variables
load_dotenv()


class BlobStorageManager:
    """
    Manages blob storage operations with a folder-per-email structure.
    Structure: {email_id}/
                  - email_metadata.json
                  - attachments/
                      - file1.pdf
                      - file2.txt
                  - output/
                      - processing_result.json
    """

    def __init__(self):
        """Initialize Blob Storage client."""
        self.storage_connection_string = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
        self.storage_account_name = os.getenv("AZURE_STORAGE_ACCOUNT_NAME")
        self.storage_account_key = os.getenv("AZURE_STORAGE_ACCOUNT_KEY")
        self.container_name = os.getenv("AZURE_STORAGE_CONTAINER_NAME", "email-attachments")
        self.auth_method = None  # Will be set during initialization
        
        # Initialize blob service client
        self._initialize_blob_client()

    def _initialize_blob_client(self):
        """
        Initialize Azure Blob Storage client.
        Authentication priority:
        1. Managed Identity (DefaultAzureCredential) - Most secure
        2. Connection String - For development
        3. Account Key - Legacy fallback
        """
        auth_method = None
        self.blob_service_client = None  # Initialize to None
        
        try:
            # Priority 1: Try Managed Identity first (best practice for Azure)
            if self.storage_account_name and not self.storage_connection_string:
                try:
                    account_url = f"https://{self.storage_account_name}.blob.core.windows.net"
                    credential = DefaultAzureCredential()
                    
                    # Test the credential by attempting to create client
                    test_client = BlobServiceClient(
                        account_url=account_url,
                        credential=credential
                    )
                    
                    # Verify connection works
                    test_client.get_account_information()
                    
                    # If successful, use this client
                    self.blob_service_client = test_client
                    auth_method = "Managed Identity (DefaultAzureCredential)"
                    print(f"✅ Blob Storage authenticated via: {auth_method}")
                    
                except Exception as e:
                    print(f"ℹ️  Managed Identity not available: {e}")
                    # Fall through to try other methods
                    self.blob_service_client = None
            
            # Priority 2: Connection String (common for development)
            if self.blob_service_client is None and self.storage_connection_string:
                try:
                    self.blob_service_client = BlobServiceClient.from_connection_string(
                        self.storage_connection_string
                    )
                    # Verify connection
                    self.blob_service_client.get_account_information()
                    auth_method = "Connection String"
                    print(f"✅ Blob Storage authenticated via: {auth_method}")
                except Exception as e:
                    print(f"⚠️  Connection String authentication failed: {e}")
                    self.blob_service_client = None
            
            # Priority 3: Account Key (legacy fallback)
            if self.blob_service_client is None and self.storage_account_name and self.storage_account_key:
                try:
                    account_url = f"https://{self.storage_account_name}.blob.core.windows.net"
                    self.blob_service_client = BlobServiceClient(
                        account_url=account_url,
                        credential=self.storage_account_key
                    )
                    # Verify connection
                    self.blob_service_client.get_account_information()
                    auth_method = "Account Key"
                    print(f"✅ Blob Storage authenticated via: {auth_method}")
                except Exception as e:
                    print(f"❌ Account Key authentication failed: {e}")
                    raise ValueError(f"Failed to authenticate with Account Key: {e}")
            
            # If no method worked
            if self.blob_service_client is None:
                raise ValueError(
                    "Failed to initialize Blob Storage client. "
                    "Please configure one of: "
                    "1. Managed Identity (recommended for Azure deployments), "
                    "2. AZURE_STORAGE_CONNECTION_STRING, "
                    "3. AZURE_STORAGE_ACCOUNT_NAME + AZURE_STORAGE_ACCOUNT_KEY"
                )
            
            # Create container if it doesn't exist
            try:
                self.blob_service_client.create_container(self.container_name)
                print(f"📦 Created blob container: {self.container_name}")
            except Exception:
                pass  # Container already exists
            
            # Store auth method for display in settings
            self.auth_method = auth_method
                
        except Exception as e:
            raise ValueError(f"Failed to initialize Blob Storage client: {e}")

    def save_email_to_blob(
        self, 
        email_id: str,
        email_metadata: Dict[str, Any],
        attachments: List[Dict[str, Any]]
    ) -> str:
        """
        Save email metadata and attachments to blob storage.
        
        Args:
            email_id: Unique email identifier
            email_metadata: Email metadata dictionary
            attachments: List of attachment dictionaries with 'filename', 'content', 'content_type'
            
        Returns:
            Base folder path in blob storage
        """
        try:
            # Base folder path
            base_path = f"{email_id}"
            
            # Save email metadata
            metadata_path = f"{base_path}/email_metadata.json"
            metadata_json = json.dumps(email_metadata, indent=2)
            self._upload_blob(metadata_path, metadata_json.encode('utf-8'), 'application/json')
            
            # Save attachments
            attachment_info = []
            for attachment in attachments:
                filename = attachment['filename']
                content = attachment['content']
                content_type = attachment['content_type']
                
                attachment_path = f"{base_path}/attachments/{filename}"
                blob_url = self._upload_blob(attachment_path, content, content_type)
                
                attachment_info.append({
                    "filename": filename,
                    "content_type": content_type,
                    "size": len(content),
                    "blob_path": attachment_path,
                    "blob_url": blob_url
                })
            
            # Update metadata with attachment info
            email_metadata['attachments'] = attachment_info
            metadata_json = json.dumps(email_metadata, indent=2)
            self._upload_blob(metadata_path, metadata_json.encode('utf-8'), 'application/json')
            
            return base_path
            
        except Exception as e:
            raise Exception(f"Failed to save email to blob storage: {e}")

    def save_processing_result(self, email_id: str, result: Dict[str, Any]):
        """
        Save processing result to output folder.
        
        Args:
            email_id: Email identifier
            result: Processing result dictionary
        """
        try:
            output_path = f"{email_id}/output/processing_result.json"
            result_json = json.dumps(result, indent=2)
            self._upload_blob(output_path, result_json.encode('utf-8'), 'application/json')
        except Exception as e:
            raise Exception(f"Failed to save processing result: {e}")

    def _upload_blob(self, blob_path: str, content: bytes, content_type: str) -> str:
        """Upload content to blob storage."""
        try:
            blob_client = self.blob_service_client.get_blob_client(
                container=self.container_name,
                blob=blob_path
            )
            
            # Create ContentSettings object
            content_settings = ContentSettings(content_type=content_type)
            
            blob_client.upload_blob(
                content,
                overwrite=True,
                content_settings=content_settings
            )
            
            return blob_client.url
        except Exception as e:
            raise Exception(f"Failed to upload blob: {e}")

    def list_all_emails(self) -> List[Dict[str, Any]]:
        """
        List all emails in blob storage.
        
        Returns:
            List of email metadata dictionaries
        """
        try:
            container_client = self.blob_service_client.get_container_client(self.container_name)
            
            # Get all email_metadata.json files
            emails = []
            blob_list = container_client.list_blobs()
            
            for blob in blob_list:
                if blob.name.endswith('/email_metadata.json'):
                    # Download and parse metadata
                    blob_client = container_client.get_blob_client(blob.name)
                    content = blob_client.download_blob().readall()
                    metadata = json.loads(content.decode('utf-8'))
                    
                    # Check if processing result exists
                    email_id = blob.name.split('/')[0]
                    result_path = f"{email_id}/output/processing_result.json"
                    
                    try:
                        result_blob = container_client.get_blob_client(result_path)
                        result_content = result_blob.download_blob().readall()
                        processing_result = json.loads(result_content.decode('utf-8'))
                        metadata['processing_result'] = processing_result
                        metadata['status'] = 'processed'
                    except Exception:
                        metadata['processing_result'] = None
                        metadata['status'] = 'pending'
                    
                    emails.append(metadata)
            
            # Sort by timestamp (newest first)
            emails.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
            
            return emails
            
        except Exception as e:
            st.error(f"Failed to list emails: {e}")
            return []

    def download_attachment(self, blob_path: str) -> bytes:
        """Download attachment from blob storage."""
        try:
            blob_client = self.blob_service_client.get_blob_client(
                container=self.container_name,
                blob=blob_path
            )
            return blob_client.download_blob().readall()
        except Exception as e:
            raise Exception(f"Failed to download attachment: {e}")


class StreamlitEmailProcessor:
    """Handles email processing through the orchestrator."""
    
    def __init__(self, blob_manager: BlobStorageManager):
        """Initialize with blob storage manager."""
        self.blob_manager = blob_manager
        self.orchestrator = None

    async def process_email_from_blob(self, email_id: str, email_metadata: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process an email that's already in blob storage.
        Downloads attachment content and passes to extractor agent.
        
        Args:
            email_id: Email identifier
            email_metadata: Email metadata from blob storage
            
        Returns:
            Processing result dictionary
        """
        try:
            # Initialize orchestrator if needed
            if self.orchestrator is None:
                self.orchestrator = MailDocumentOrchestrator()
            
            # Prepare email data for orchestrator
            email_data = {
                "id": email_id,
                "subject": email_metadata.get('subject', ''),
                "from": email_metadata.get('from', ''),
                "body": email_metadata.get('body', ''),
                "received_time": email_metadata.get('timestamp', ''),
                "has_attachments": len(email_metadata.get('attachments', [])) > 0,
                "attachments": email_metadata.get('attachments', [])
            }
            
            # Process through classifier
            classification = self.orchestrator.classifier_agent.classify_email(email_data)
            
            # Process attachments through extractor
            extractions = []
            if email_data['attachments']:
                # Download attachment content from blob storage
                documents_content = []
                for attachment in email_data['attachments']:
                    try:
                        blob_path = attachment.get('blob_path')
                        if blob_path:
                            content = self.blob_manager.download_attachment(blob_path)
                            documents_content.append(content)
                        else:
                            documents_content.append(None)
                    except Exception as e:
                        print(f"⚠️  Failed to download attachment {attachment.get('filename')}: {e}")
                        documents_content.append(None)
                
                # Pass both attachments metadata and content to extractor
                extractions = self.orchestrator.extractor_agent.extract_batch(
                    email_data['attachments'],
                    documents_content=documents_content
                )
            
            # Build result
            result = {
                "email_id": email_id,
                "email_subject": email_data['subject'],
                "email_from": email_data['from'],
                "timestamp": email_metadata.get('timestamp'),
                "classification": classification,
                "extractions": extractions,
                "processed_at": datetime.now().isoformat()
            }
            
            # Save result to blob storage
            self.blob_manager.save_processing_result(email_id, result)
            
            return result
            
        except Exception as e:
            error_result = {
                "email_id": email_id,
                "error": str(e),
                "processed_at": datetime.now().isoformat()
            }
            self.blob_manager.save_processing_result(email_id, error_result)
            raise


# Streamlit App Configuration
st.set_page_config(
    page_title="Mail Document Classifier",
    page_icon="📧",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Initialize session state
if 'blob_manager' not in st.session_state:
    try:
        st.session_state.blob_manager = BlobStorageManager()
    except Exception as e:
        st.error(f"Failed to initialize blob storage: {e}")
        st.stop()

if 'processor' not in st.session_state:
    st.session_state.processor = StreamlitEmailProcessor(st.session_state.blob_manager)


# Sidebar Navigation
st.sidebar.title("📧 Mail Classifier")
page = st.sidebar.radio(
    "Navigation",
    ["📨 New Email", "📊 Dashboard", "⚙️ Settings"]
)


# ============================================================================
# PAGE: NEW EMAIL
# ============================================================================
if page == "📨 New Email":
    st.title("📨 Send New Email")
    st.markdown("---")
    
    with st.form("email_form"):
        st.subheader("Email Details")
        
        col1, col2 = st.columns(2)
        
        with col1:
            from_email = st.text_input(
                "From",
                value="test@synthetic.invalid",
                placeholder="sender@synthetic.invalid"
            )
        
        with col2:
            subject = st.text_input(
                "Subject",
                placeholder="Enter email subject"
            )
        
        body = st.text_area(
            "Email Body",
            placeholder="Enter email content...",
            height=200
        )
        
        st.subheader("Attachments")
        uploaded_files = st.file_uploader(
            "Upload attachments",
            accept_multiple_files=True,
            help="Upload PDF, TXT, DOC, or other document files"
        )
        
        # Display uploaded files
        if uploaded_files:
            st.write(f"**{len(uploaded_files)} file(s) selected:**")
            for file in uploaded_files:
                st.write(f"- {file.name} ({file.size} bytes)")
        
        col1, col2, col3 = st.columns([1, 1, 2])
        with col1:
            send_button = st.form_submit_button("📤 Send Email", type="primary")
        with col2:
            process_immediately = st.checkbox("Process immediately", value=True)
    
    if send_button:
        if not subject:
            st.error("⚠️ Please enter a subject")
        elif not body:
            st.error("⚠️ Please enter email body")
        else:
            with st.spinner("Sending email..."):
                try:
                    # Generate unique email ID
                    email_id = f"email_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
                    
                    # Prepare email metadata
                    email_metadata = {
                        "id": email_id,
                        "from": from_email,
                        "subject": subject,
                        "body": body,
                        "timestamp": datetime.now().isoformat(),
                        "has_attachments": len(uploaded_files) > 0 if uploaded_files else False
                    }
                    
                    # Prepare attachments
                    attachments = []
                    if uploaded_files:
                        for file in uploaded_files:
                            content = file.read()
                            attachments.append({
                                "filename": file.name,
                                "content": content,
                                "content_type": file.type or "application/octet-stream"
                            })
                    
                    # Save to blob storage
                    base_path = st.session_state.blob_manager.save_email_to_blob(
                        email_id,
                        email_metadata,
                        attachments
                    )
                    
                    st.success(f"✅ Email sent successfully! ID: {email_id}")
                    
                    # Process immediately if requested
                    if process_immediately:
                        with st.spinner("Processing email..."):
                            try:
                                result = asyncio.run(
                                    st.session_state.processor.process_email_from_blob(
                                        email_id,
                                        email_metadata
                                    )
                                )
                                
                                st.success("✅ Email processed successfully!")
                                
                                # Display results
                                st.subheader("Processing Results")
                                
                                if result.get('classification'):
                                    st.write("**Classification:**")
                                    classification = result['classification']
                                    col1, col2 = st.columns(2)
                                    with col1:
                                        st.metric("Category", classification.get('category', 'Unknown'))
                                    with col2:
                                        st.metric("Confidence", f"{classification.get('confidence', 0)}%")
                                
                                if result.get('extractions'):
                                    st.write("**Document Extractions:**")
                                    for extraction in result['extractions']:
                                        with st.expander(f"📄 {extraction.get('filename', 'Unknown')}"):
                                            if extraction.get('success'):
                                                st.write(f"**Status:** ✅ Success")
                                                markdown_content = extraction.get('markdown', '')
                                                if markdown_content:
                                                    st.write(f"**Content Preview:**")
                                                    # Show first 500 characters
                                                    preview = markdown_content[:500] + ("..." if len(markdown_content) > 500 else "")
                                                    st.text_area(
                                                        "Extracted Content",
                                                        preview,
                                                        height=150,
                                                        key=f"extract_{extraction.get('filename')}"
                                                    )
                                                    st.write(f"**Total characters:** {extraction.get('character_count', len(markdown_content))}")
                                                else:
                                                    st.warning("No content extracted")
                                            else:
                                                st.write(f"**Status:** ❌ Failed")
                                                st.write(f"**Error:** {extraction.get('error', 'Unknown error')}")
                                
                            except Exception as e:
                                st.error(f"❌ Processing failed: {e}")
                    
                    st.info("💡 Check the Dashboard to view all processed emails")
                    
                except Exception as e:
                    st.error(f"❌ Failed to send email: {e}")


# ============================================================================
# PAGE: DASHBOARD
# ============================================================================
elif page == "📊 Dashboard":
    st.title("📊 Email Processing Dashboard")
    st.markdown("---")
    
    # Refresh button
    col1, col2, col3 = st.columns([1, 1, 4])
    with col1:
        if st.button("🔄 Refresh", use_container_width=True):
            st.rerun()
    with col2:
        auto_process = st.checkbox("Auto-process pending", value=False)
    
    # Load emails from blob storage
    with st.spinner("Loading emails..."):
        emails = st.session_state.blob_manager.list_all_emails()
    
    if not emails:
        st.info("📭 No emails found. Send your first email using the 'New Email' page.")
    else:
        # Summary metrics
        st.subheader("📈 Summary")
        col1, col2, col3, col4 = st.columns(4)
        
        total_emails = len(emails)
        processed_emails = len([e for e in emails if e.get('status') == 'processed'])
        pending_emails = total_emails - processed_emails
        total_attachments = sum(len(e.get('attachments', [])) for e in emails)
        
        with col1:
            st.metric("Total Emails", total_emails)
        with col2:
            st.metric("Processed", processed_emails)
        with col3:
            st.metric("Pending", pending_emails)
        with col4:
            st.metric("Total Attachments", total_attachments)
        
        st.markdown("---")
        
        # Category breakdown (for processed emails)
        if processed_emails > 0:
            st.subheader("📊 Category Breakdown")
            categories = {}
            for email in emails:
                if email.get('status') == 'processed':
                    result = email.get('processing_result', {})
                    classification = result.get('classification', {})
                    category = classification.get('category', 'Unknown')
                    categories[category] = categories.get(category, 0) + 1
            
            # Display as columns
            cols = st.columns(len(categories) if categories else 1)
            for idx, (category, count) in enumerate(sorted(categories.items())):
                with cols[idx]:
                    st.metric(category, count)
            
            st.markdown("---")
        
        # Email table
        st.subheader("📧 All Emails")
        
        # Filters
        col1, col2 = st.columns([1, 3])
        with col1:
            status_filter = st.selectbox(
                "Filter by status",
                ["All", "Processed", "Pending"]
            )
        
        # Apply filters
        filtered_emails = emails
        if status_filter == "Processed":
            filtered_emails = [e for e in emails if e.get('status') == 'processed']
        elif status_filter == "Pending":
            filtered_emails = [e for e in emails if e.get('status') == 'pending']
        
        # Display emails
        for email in filtered_emails:
            with st.expander(
                f"{'✅' if email.get('status') == 'processed' else '⏳'} "
                f"{email.get('subject', 'No subject')} - "
                f"{email.get('from', 'Unknown')} - "
                f"{email.get('timestamp', 'Unknown time')[:10]}"
            ):
                col1, col2 = st.columns([2, 1])
                
                with col1:
                    st.write("**Email Details:**")
                    st.write(f"**ID:** `{email.get('id', 'Unknown')}`")
                    st.write(f"**From:** {email.get('from', 'Unknown')}")
                    st.write(f"**Subject:** {email.get('subject', 'No subject')}")
                    st.write(f"**Timestamp:** {email.get('timestamp', 'Unknown')}")
                    st.write(f"**Status:** {email.get('status', 'Unknown').upper()}")
                    
                    st.write("**Body:**")
                    st.text_area(
                        "Body",
                        email.get('body', 'No body'),
                        height=100,
                        key=f"body_{email.get('id')}",
                        label_visibility="collapsed"
                    )
                
                with col2:
                    st.write("**Attachments:**")
                    attachments = email.get('attachments', [])
                    if attachments:
                        for att in attachments:
                            st.write(f"- 📎 {att.get('filename', 'Unknown')} ({att.get('size', 0)} bytes)")
                    else:
                        st.write("No attachments")
                    
                    # Process button for pending emails
                    if email.get('status') == 'pending':
                        if st.button(
                            "⚡ Process Now",
                            key=f"process_{email.get('id')}",
                            use_container_width=True
                        ):
                            with st.spinner("Processing..."):
                                try:
                                    result = asyncio.run(
                                        st.session_state.processor.process_email_from_blob(
                                            email.get('id'),
                                            email
                                        )
                                    )
                                    st.success("✅ Processed successfully!")
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"❌ Processing failed: {e}")
                
                # Display processing results if available
                if email.get('status') == 'processed' and email.get('processing_result'):
                    st.write("---")
                    st.write("**Processing Results:**")
                    
                    result = email['processing_result']
                    
                    # Classification
                    if result.get('classification'):
                        classification = result['classification']
                        col1, col2 = st.columns(2)
                        with col1:
                            st.metric("Category", classification.get('category', 'Unknown'))
                        with col2:
                            st.metric("Confidence", f"{classification.get('confidence', 0)}%")
                    
                    # Extractions
                    if result.get('extractions'):
                        st.write("**Extracted Documents:**")
                        for extraction in result['extractions']:
                            status_icon = "✅" if extraction.get('success') else "❌"
                            st.write(f"{status_icon} {extraction.get('filename', 'Unknown')}")
                            if extraction.get('success'):
                                markdown_content = extraction.get('markdown', '')
                                if markdown_content:
                                    content_preview = markdown_content[:200]
                                    st.text(f"{content_preview}{'...' if len(markdown_content) > 200 else ''}")
                                    st.caption(f"Characters: {extraction.get('character_count', len(markdown_content))}")
                                else:
                                    st.caption("No content extracted")


# ============================================================================
# PAGE: SETTINGS
# ============================================================================
elif page == "⚙️ Settings":
    st.title("⚙️ Settings")
    st.markdown("---")
    
    st.subheader("Azure Blob Storage Configuration")
    
    col1, col2, col3 = st.columns(3)
    
    with col1:
        st.write("**Storage Account:**")
        storage_account = os.getenv("AZURE_STORAGE_ACCOUNT_NAME", "Not configured")
        st.code(storage_account)
    
    with col2:
        st.write("**Container Name:**")
        container_name = os.getenv("AZURE_STORAGE_CONTAINER_NAME", "email-attachments")
        st.code(container_name)
    
    with col3:
        st.write("**Authentication Method:**")
        auth_method = getattr(st.session_state.blob_manager, 'auth_method', 'Unknown')
        # Color code based on security
        if auth_method and "Managed Identity" in auth_method:
            st.success(f"🔐 {auth_method}")
        elif auth_method and "Connection String" in auth_method:
            st.warning(f"🔑 {auth_method}")
        elif auth_method and "Account Key" in auth_method:
            st.info(f"🗝️ {auth_method}")
        else:
            st.code(auth_method)
    
    # Security recommendation
    if auth_method and "Managed Identity" not in auth_method:
        st.info(
            "💡 **Security Recommendation:** For production deployments on Azure, "
            "use Managed Identity authentication instead of connection strings or account keys. "
            "It provides better security without storing credentials in your application."
        )
    
    st.markdown("---")
    
    st.subheader("Microsoft Graph API Configuration")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.write("**Tenant ID:**")
        tenant_id = os.getenv("MICROSOFT_TENANT_ID", "Not configured")
        st.code(tenant_id[:8] + "..." if tenant_id != "Not configured" else tenant_id)
    
    with col2:
        st.write("**Client ID:**")
        client_id = os.getenv("MICROSOFT_CLIENT_ID", "Not configured")
        st.code(client_id[:8] + "..." if client_id != "Not configured" else client_id)
    
    st.markdown("---")
    
    # Authentication Methods Explanation
    with st.expander("ℹ️ About Authentication Methods", expanded=False):
        st.write("""
        **Authentication Priority Order:**
        
        1. **🔐 Managed Identity (Recommended)**
           - Most secure option for Azure deployments
           - No credentials stored in application
           - Automatic credential rotation
           - **Setup:** Assign a Managed Identity to your Azure resource and grant it "Storage Blob Data Contributor" role
           - **Required:** `AZURE_STORAGE_ACCOUNT_NAME` environment variable
        
        2. **🔑 Connection String**
           - Good for local development
           - Contains both account name and key
           - **Required:** `AZURE_STORAGE_CONNECTION_STRING` environment variable
        
        3. **🗝️ Account Key (Legacy)**
           - Fallback option
           - Less secure than Managed Identity
           - **Required:** `AZURE_STORAGE_ACCOUNT_NAME` and `AZURE_STORAGE_ACCOUNT_KEY`
        
        **For Azure App Service / Container Apps / AKS:**
        ```bash
        # 1. Enable Managed Identity on your resource
        az webapp identity assign --name <app-name> --resource-group <rg-name>
        
        # 2. Grant access to storage account
        az role assignment create \\
          --role "Storage Blob Data Contributor" \\
          --assignee <managed-identity-principal-id> \\
          --scope /subscriptions/<sub-id>/resourceGroups/<rg-name>/providers/Microsoft.Storage/storageAccounts/<storage-name>
        
        # 3. Set only the storage account name (no keys needed!)
        az webapp config appsettings set \\
          --name <app-name> \\
          --resource-group <rg-name> \\
          --settings AZURE_STORAGE_ACCOUNT_NAME=<storage-name>
        ```
        """)
    
    st.markdown("---")
    
    st.subheader("About")
    st.write("""
    **Mail Document Classifier** is a multi-agent system that:
    - Classifies emails into categories
    - Extracts content from document attachments
    - Provides a web interface for email management
    
    **Architecture:**
    - 🤖 Mail Agent: Handles email retrieval and storage
    - 🎯 Classifier Agent: Categorizes emails using AI
    - 📄 Extractor Agent: Extracts document content
    - 🎼 Orchestrator: Coordinates agent execution
    """)
    
    st.markdown("---")
    
    # Danger zone
    st.subheader("🚨 Danger Zone")
    if st.button("🗑️ Clear All Emails", type="secondary"):
        st.warning("⚠️ This action cannot be undone!")
        confirm = st.checkbox("I understand and want to delete all emails")
        if confirm:
            if st.button("Confirm Delete", type="primary"):
                st.error("Delete functionality not implemented for safety")


# Footer
st.sidebar.markdown("---")
st.sidebar.markdown(
    """
    <div style='text-align: center; color: gray; font-size: 12px;'>
    Mail Document Classifier v1.0<br>
    Multi-Agent System with Azure AI
    </div>
    """,
    unsafe_allow_html=True
)
