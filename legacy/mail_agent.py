"""
Mail Agent - Retrieves emails from Office 365 and saves attachments to Azure Blob Storage.
Based on Logic App functionality for email monitoring and attachment processing.
"""

import os
import base64
from datetime import datetime
from typing import List, Dict, Any, Optional
from dotenv import load_dotenv

from azure.identity import ClientSecretCredential, InteractiveBrowserCredential, DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, BlobClient
from msgraph import GraphServiceClient
from msgraph.generated.users.item.messages.messages_request_builder import MessagesRequestBuilder
from msgraph.generated.models.message import Message

# Load environment variables
load_dotenv()


class MailAgent:
    """
    Mail Agent that connects to Office 365 mailbox using Microsoft Graph API,
    retrieves emails with attachments, and saves them to Azure Blob Storage.
    """

    def __init__(self):
        """Initialize Mail Agent with Microsoft Graph and Azure Blob Storage clients."""
        self.tenant_id = os.getenv("MICROSOFT_TENANT_ID")
        self.client_id = os.getenv("MICROSOFT_CLIENT_ID")
        self.client_secret = os.getenv("MICROSOFT_CLIENT_SECRET")
        self.user_email = os.getenv("OFFICE365_USER_EMAIL")
        self.mailbox_folder_id = os.getenv("OFFICE365_MAILBOX_FOLDER_ID", "inbox")
        self.fetch_only_with_attachments = os.getenv("FETCH_ONLY_WITH_ATTACHMENTS", "true").lower() == "true"
        
        # Azure Blob Storage configuration
        self.storage_connection_string = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
        self.storage_account_name = os.getenv("AZURE_STORAGE_ACCOUNT_NAME")
        self.storage_account_key = os.getenv("AZURE_STORAGE_ACCOUNT_KEY")
        self.container_name = os.getenv("AZURE_STORAGE_CONTAINER_NAME", "email-attachments")
        
        # Initialize clients
        self._initialize_graph_client()
        self._initialize_blob_client()
        
        print(f"✅ Mail Agent initialized")
        print(f"   User: {self.user_email}")
        print(f"   Container: {self.container_name}")
        print(f"   Fetch only with attachments: {self.fetch_only_with_attachments}")

    def _initialize_graph_client(self):
        """Initialize Microsoft Graph API client."""
        if not all([self.tenant_id, self.client_id, self.client_secret]):
            raise ValueError("Missing Microsoft Graph API credentials. Check MICROSOFT_TENANT_ID, MICROSOFT_CLIENT_ID, and MICROSOFT_CLIENT_SECRET.")
        
        # Create credential
        credential = ClientSecretCredential(
            tenant_id=self.tenant_id,
            client_id=self.client_id,
            client_secret=self.client_secret
        )
        #Alternatively - Interactive browser based credentials (for testing)
        #credential = InteractiveBrowserCredential(
        #    tenant_id=self.tenant_id,
        #    client_id=self.client_id
        #)

        # Initialize Graph client
        self.graph_client = GraphServiceClient(
            credentials=credential,
            scopes=['https://graph.microsoft.com/.default']
        )

    def _initialize_blob_client(self):
        """Initialize Azure Blob Storage client."""
        try:
            if self.storage_connection_string:
                self.blob_service_client = BlobServiceClient.from_connection_string(
                    self.storage_connection_string
                )
            elif self.storage_account_name and self.storage_account_key:
                account_url = f"https://{self.storage_account_name}.blob.core.windows.net"
                self.blob_service_client = BlobServiceClient(
                    account_url=account_url,
                    credential=self.storage_account_key
                )
            else:
                # Try using DefaultAzureCredential (managed identity or Azure CLI)
                account_url = f"https://{self.storage_account_name}.blob.core.windows.net"
                self.blob_service_client = BlobServiceClient(
                    account_url=account_url,
                    credential=DefaultAzureCredential(
                        exclude_environment_credential=True,
                        exclude_managed_identity_credential=True
                    )
                )
            
            # Create container if it doesn't exist
            try:
                self.blob_service_client.create_container(self.container_name)
                print(f"📦 Created blob container: {self.container_name}")
            except Exception:
                # Container already exists
                pass
                
        except Exception as e:
            raise ValueError(f"Failed to initialize Blob Storage client: {e}")

    async def fetch_new_emails(self, max_emails: int = 10, unread_only: bool = True) -> List[Dict[str, Any]]:
        """
        Fetch new emails from Office 365 mailbox.
        
        Args:
            max_emails: Maximum number of emails to fetch
            unread_only: Only fetch unread emails
            
        Returns:
            List of email data dictionaries
        """
        try:
            print(f"\n📧 Fetching emails from {self.user_email}...")
            
            # Build query parameters
            query_params = MessagesRequestBuilder.MessagesRequestBuilderGetQueryParameters(
                top=max_emails,
                orderby=["receivedDateTime DESC"]
            )
            
            if unread_only:
                query_params.filter = "isRead eq false"
            
            if self.fetch_only_with_attachments:
                if query_params.filter:
                    query_params.filter += " and hasAttachments eq true"
                else:
                    query_params.filter = "hasAttachments eq true"
            
            request_config = MessagesRequestBuilder.MessagesRequestBuilderGetRequestConfiguration(
                query_parameters=query_params
            )
            
            # Fetch messages
            messages = await self.graph_client.users.by_user_id(self.user_email).messages.get(
                request_configuration=request_config
            )
            
            if not messages or not messages.value:
                print("   No new emails found.")
                return []
            
            print(f"   Found {len(messages.value)} email(s)")
            
            # Process emails
            email_data_list = []
            for message in messages.value:
                email_data = await self._process_email(message)
                if email_data:
                    email_data_list.append(email_data)
            
            return email_data_list
            
        except Exception as e:
            print(f"❌ Error fetching emails: {e}")
            raise

    async def _process_email(self, message: Message) -> Optional[Dict[str, Any]]:
        """
        Process a single email message.
        
        Args:
            message: Graph API Message object
            
        Returns:
            Dictionary with email data and attachment information
        """
        try:
            email_id = message.id
            subject = message.subject or "(No Subject)"
            from_email = message.from_.email_address.address if message.from_ else "Unknown"
            received_time = message.received_date_time
            body = message.body.content if message.body else ""
            has_attachments = message.has_attachments
            
            print(f"\n   📨 Processing: {subject}")
            print(f"      From: {from_email}")
            print(f"      Received: {received_time}")
            print(f"      Has attachments: {has_attachments}")
            
            email_data = {
                "id": email_id,
                "subject": subject,
                "from": from_email,
                "received_time": str(received_time),
                "body": body,
                "has_attachments": has_attachments,
                "attachments": []
            }
            
            # Process attachments if present
            if has_attachments:
                attachments = await self._process_attachments(email_id, subject)
                email_data["attachments"] = attachments
            
            return email_data
            
        except Exception as e:
            print(f"   ⚠️  Error processing email: {e}")
            return None

    async def _process_attachments(self, email_id: str, email_subject: str) -> List[Dict[str, Any]]:
        """
        Retrieve and save email attachments to Azure Blob Storage.
        Uses structured folder: {email_id}/attachments/{filename}
        
        Args:
            email_id: Email message ID
            email_subject: Email subject for folder organization
            
        Returns:
            List of attachment metadata
        """
        try:
            # Fetch attachments
            attachments_response = await self.graph_client.users.by_user_id(
                self.user_email
            ).messages.by_message_id(email_id).attachments.get()
            
            if not attachments_response or not attachments_response.value:
                return []
            
            attachment_list = []
            
            for idx, attachment in enumerate(attachments_response.value):
                try:
                    filename = attachment.name
                    content_type = getattr(attachment, 'content_type', 'application/octet-stream')
                    size = getattr(attachment, 'size', 0)
                    
                    # Get attachment content
                    content_bytes = base64.b64decode(attachment.content_bytes)
                    
                    # Create blob path: email_id/attachments/filename
                    # Use structured folder format to match Streamlit app
                    blob_path = f"{email_id}/attachments/{filename}"
                    
                    # Upload to blob storage
                    blob_url = self._upload_to_blob(blob_path, content_bytes, content_type)
                    
                    print(f"      ✅ Saved attachment: {filename} ({size} bytes)")
                    
                    attachment_list.append({
                        "filename": filename,
                        "content_type": content_type,
                        "size": size,
                        "blob_url": blob_url,
                        "blob_path": blob_path
                    })
                    
                except Exception as e:
                    print(f"      ⚠️  Error processing attachment {attachment.name}: {e}")
                    continue
            
            return attachment_list
            
        except Exception as e:
            print(f"   ⚠️  Error fetching attachments: {e}")
            return []

    def _upload_to_blob(self, blob_path: str, content: bytes, content_type: str) -> str:
        """
        Upload content to Azure Blob Storage.
        
        Args:
            blob_path: Path within container
            content: File content bytes
            content_type: MIME type
            
        Returns:
            Blob URL (without SAS token)
        """
        try:
            blob_client = self.blob_service_client.get_blob_client(
                container=self.container_name,
                blob=blob_path
            )
            
            # Upload with content type
            blob_client.upload_blob(
                content,
                overwrite=True,
                content_settings={
                    "content_type": content_type
                }
            )
            
            return blob_client.url
            
        except Exception as e:
            raise Exception(f"Failed to upload to blob storage: {e}")

    async def mark_email_as_read(self, email_id: str):
        """
        Mark an email as read.
        
        Args:
            email_id: Email message ID
        """
        try:
            message = Message()
            message.is_read = True
            
            await self.graph_client.users.by_user_id(
                self.user_email
            ).messages.by_message_id(email_id).patch(message)
            
            print(f"   ✅ Marked email as read: {email_id}")
            
        except Exception as e:
            print(f"   ⚠️  Error marking email as read: {e}")


if __name__ == "__main__":
    """Test the Mail Agent."""
    import asyncio
    
    async def test_mail_agent():
        try:
            agent = MailAgent()
            emails = await agent.fetch_new_emails(max_emails=5, unread_only=False)
            
            print(f"\n📊 Summary:")
            print(f"   Total emails processed: {len(emails)}")
            
            for email in emails:
                print(f"\n   Email: {email['subject']}")
                print(f"   Attachments: {len(email['attachments'])}")
                for att in email['attachments']:
                    print(f"      - {att['filename']} ({att['size']} bytes)")
            
        except Exception as e:
            print(f"❌ Test failed: {e}")
    
    asyncio.run(test_mail_agent())
