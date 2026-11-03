"""
Multi-Agent Orchestrator - Coordinates sequential execution of Mail, Classifier, and Extractor agents.
Implements the pipeline: Mail Agent -> Classifier Agent -> Document Extractor Agent
"""

import os
import json
from datetime import datetime
from typing import List, Dict, Any, Optional
from dotenv import load_dotenv

from azure.storage.blob import BlobServiceClient, ContentSettings
from azure.identity import DefaultAzureCredential

from mail_agent import MailAgent
from classifier_agent import ClassifierAgent
from extractor_agent import DocumentExtractorAgent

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
        self.auth_method = None
        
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
        self.blob_service_client = None
        
        try:
            # Priority 1: Try Managed Identity first (best practice for Azure)
            if self.storage_account_name and not self.storage_connection_string:
                try:
                    account_url = f"https://{self.storage_account_name}.blob.core.windows.net"
                    credential = DefaultAzureCredential()
                    
                    test_client = BlobServiceClient(
                        account_url=account_url,
                        credential=credential
                    )
                    
                    # Verify connection works
                    test_client.get_account_information()
                    
                    self.blob_service_client = test_client
                    self.auth_method = "Managed Identity (DefaultAzureCredential)"
                    print(f"✅ Blob Storage authenticated via: {self.auth_method}")
                    
                except Exception as e:
                    print(f"ℹ️  Managed Identity not available: {e}")
                    self.blob_service_client = None
            
            # Priority 2: Connection String
            if self.blob_service_client is None and self.storage_connection_string:
                try:
                    self.blob_service_client = BlobServiceClient.from_connection_string(
                        self.storage_connection_string
                    )
                    self.blob_service_client.get_account_information()
                    self.auth_method = "Connection String"
                    print(f"✅ Blob Storage authenticated via: {self.auth_method}")
                except Exception as e:
                    print(f"⚠️  Connection String authentication failed: {e}")
                    self.blob_service_client = None
            
            # Priority 3: Account Key
            if self.blob_service_client is None and self.storage_account_name and self.storage_account_key:
                try:
                    account_url = f"https://{self.storage_account_name}.blob.core.windows.net"
                    self.blob_service_client = BlobServiceClient(
                        account_url=account_url,
                        credential=self.storage_account_key
                    )
                    self.blob_service_client.get_account_information()
                    self.auth_method = "Account Key"
                    print(f"✅ Blob Storage authenticated via: {self.auth_method}")
                except Exception as e:
                    print(f"❌ Account Key authentication failed: {e}")
                    raise ValueError(f"Failed to authenticate with Account Key: {e}")
            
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
                
        except Exception as e:
            raise ValueError(f"Failed to initialize Blob Storage client: {e}")

    def save_email_metadata(self, email_id: str, email_data: Dict[str, Any]):
        """
        Save email metadata to blob storage.
        
        Args:
            email_id: Email identifier
            email_data: Email data dictionary
        """
        try:
            metadata_path = f"{email_id}/email_metadata.json"
            metadata_json = json.dumps(email_data, indent=2, ensure_ascii=False)
            self._upload_blob(metadata_path, metadata_json.encode('utf-8'), 'application/json')
            print(f"   💾 Saved email metadata: {metadata_path}")
        except Exception as e:
            print(f"   ⚠️  Failed to save email metadata: {e}")

    def save_processing_result(self, email_id: str, result: Dict[str, Any]):
        """
        Save processing result to output folder.
        
        Args:
            email_id: Email identifier
            result: Processing result dictionary
        """
        try:
            output_path = f"{email_id}/output/processing_result.json"
            result_json = json.dumps(result, indent=2, ensure_ascii=False)
            self._upload_blob(output_path, result_json.encode('utf-8'), 'application/json')
            print(f"   💾 Saved processing result: {output_path}")
        except Exception as e:
            print(f"   ⚠️  Failed to save processing result: {e}")

    def _upload_blob(self, blob_path: str, content: bytes, content_type: str) -> str:
        """Upload content to blob storage."""
        try:
            blob_client = self.blob_service_client.get_blob_client(
                container=self.container_name,
                blob=blob_path
            )
            
            content_settings = ContentSettings(content_type=content_type)
            
            blob_client.upload_blob(
                content,
                overwrite=True,
                content_settings=content_settings
            )
            
            return blob_client.url
        except Exception as e:
            raise Exception(f"Failed to upload blob: {e}")


class MailDocumentOrchestrator:
    """
    Orchestrator that coordinates the sequential execution of three agents:
    1. Mail Agent - Fetches emails and attachments from Office 365
    2. Classifier Agent - Classifies emails into categories
    3. Document Extractor Agent - Extracts markdown from attachments
    
    Uses structured blob storage: {email_id}/email_metadata.json, attachments/, output/
    """

    def __init__(self):
        """Initialize the orchestrator with all three agents and blob storage manager."""
        print("=" * 80)
        print("MAIL DOCUMENT CLASSIFIER - MULTI-AGENT ORCHESTRATOR")
        print("=" * 80)
        
        try:
            # Initialize blob storage manager
            self.blob_manager = BlobStorageManager()
            
            # Initialize agents
            self.mail_agent = MailAgent()
            self.classifier_agent = ClassifierAgent()
            self.extractor_agent = DocumentExtractorAgent()
            
            # Configuration
            self.batch_size = int(os.getenv("EMAIL_BATCH_SIZE", "10"))
            self.debug_mode = os.getenv("DEBUG_MODE", "false").lower() == "true"
            
            print("\n" + "=" * 80)
            print("✅ ALL AGENTS INITIALIZED SUCCESSFULLY")
            print("=" * 80)
            
        except Exception as e:
            print(f"\n❌ Failed to initialize orchestrator: {e}")
            raise

    async def process_emails(
        self, 
        max_emails: int = 10, 
        unread_only: bool = True,
        extract_documents: bool = True
    ) -> Dict[str, Any]:
        """
        Execute the complete multi-agent pipeline.
        
        Args:
            max_emails: Maximum number of emails to process
            unread_only: Only process unread emails
            extract_documents: Whether to extract document content
            
        Returns:
            Processing results dictionary with all agent outputs
        """
        print("\n" + "=" * 80)
        print("STARTING MULTI-AGENT EMAIL PROCESSING PIPELINE")
        print("=" * 80)
        
        start_time = datetime.now()
        results = {
            "start_time": str(start_time),
            "end_time": None,
            "duration_seconds": None,
            "emails_processed": 0,
            "emails_classified": 0,
            "documents_extracted": 0,
            "results": []
        }
        
        try:
            # STEP 1: Mail Agent - Fetch emails
            print("\n" + "-" * 80)
            print("STEP 1: MAIL AGENT - Fetching emails from Office 365")
            print("-" * 80)
            
            emails = await self.mail_agent.fetch_new_emails(
                max_emails=max_emails,
                unread_only=unread_only
            )
            
            if not emails:
                print("\n✅ No emails to process")
                results["end_time"] = str(datetime.now())
                return results
            
            results["emails_processed"] = len(emails)
            print(f"\n✅ Fetched {len(emails)} email(s)")
            
            # Process each email through the pipeline
            for idx, email in enumerate(emails, 1):
                email_result = await self._process_single_email(
                    email, 
                    idx, 
                    len(emails),
                    extract_documents
                )
                results["results"].append(email_result)
                
                # Update counters
                if email_result.get("classification"):
                    results["emails_classified"] += 1
                if email_result.get("extractions"):
                    results["documents_extracted"] += len([
                        e for e in email_result["extractions"] if e.get("success")
                    ])
            
            # Mark emails as read
            for email in emails:
                await self.mail_agent.mark_email_as_read(email["id"])
            
            # Final summary
            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds()
            
            results["end_time"] = str(end_time)
            results["duration_seconds"] = round(duration, 2)
            
            self._print_summary(results)
            
            return results
            
        except Exception as e:
            print(f"\n❌ Pipeline error: {e}")
            results["error"] = str(e)
            results["end_time"] = str(datetime.now())
            return results

    async def _process_single_email(
        self, 
        email: Dict[str, Any], 
        index: int, 
        total: int,
        extract_documents: bool
    ) -> Dict[str, Any]:
        """
        Process a single email through all agent stages.
        Saves email metadata and processing results to blob storage.
        
        Args:
            email: Email data from Mail Agent
            index: Current email index
            total: Total emails being processed
            extract_documents: Whether to extract document content
            
        Returns:
            Complete processing result for this email
        """
        print("\n" + "=" * 80)
        print(f"PROCESSING EMAIL {index}/{total}")
        print("=" * 80)
        print(f"Subject: {email.get('subject', 'No subject')}")
        print(f"From: {email.get('from', 'Unknown')}")
        print(f"Attachments: {len(email.get('attachments', []))}")
        
        email_id = email.get("id")
        
        # Save email metadata to blob storage
        try:
            email_metadata = {
                "id": email_id,
                "subject": email.get("subject"),
                "from": email.get("from"),
                "body": email.get("body"),
                "received_time": email.get("received_time"),
                "has_attachments": email.get("has_attachments"),
                "attachments": email.get("attachments", []),
                "timestamp": datetime.now().isoformat()
            }
            self.blob_manager.save_email_metadata(email_id, email_metadata)
        except Exception as e:
            print(f"   ⚠️  Failed to save email metadata: {e}")
        
        email_result = {
            "email_id": email_id,
            "email_subject": email.get("subject"),
            "email_from": email.get("from"),
            "received_time": email.get("received_time"),
            "timestamp": datetime.now().isoformat(),
            "classification": None,
            "extractions": []
        }
        
        # STEP 2: Classifier Agent - Classify email
        print("\n" + "-" * 80)
        print("STEP 2: CLASSIFIER AGENT - Classifying email")
        print("-" * 80)
        
        try:
            classification = self.classifier_agent.classify_email(email)
            email_result["classification"] = classification
            
            print(f"\n✅ Classification complete:")
            print(f"   Category: {classification['category']}")
            print(f"   Confidence: {classification['confidence']}%")
            
        except Exception as e:
            print(f"   ⚠️  Classification failed: {e}")
            email_result["classification"] = {"error": str(e)}
        
        # STEP 3: Document Extractor Agent - Extract document content
        if extract_documents and email.get('attachments'):
            print("\n" + "-" * 80)
            print("STEP 3: DOCUMENT EXTRACTOR AGENT - Extracting documents")
            print("-" * 80)
            
            try:
                extractions = self.extractor_agent.extract_batch(email['attachments'])
                email_result["extractions"] = extractions
                
                successful = sum(1 for e in extractions if e.get('success'))
                print(f"\n✅ Document extraction complete: {successful}/{len(extractions)} successful")
                
            except Exception as e:
                print(f"   ⚠️  Document extraction failed: {e}")
                email_result["extractions"] = [{"error": str(e)}]
        else:
            print("\n⏭️  Skipping document extraction (no attachments or disabled)")
        
        # Save processing result to blob storage
        try:
            email_result["processed_at"] = datetime.now().isoformat()
            self.blob_manager.save_processing_result(email_id, email_result)
        except Exception as e:
            print(f"   ⚠️  Failed to save processing result: {e}")
        
        return email_result

    def _print_summary(self, results: Dict[str, Any]):
        """Print processing summary."""
        print("\n" + "=" * 80)
        print("PIPELINE EXECUTION SUMMARY")
        print("=" * 80)
        print(f"Duration: {results['duration_seconds']} seconds")
        print(f"Emails processed: {results['emails_processed']}")
        print(f"Emails classified: {results['emails_classified']}")
        print(f"Documents extracted: {results['documents_extracted']}")
        
        # Classification breakdown
        if results['results']:
            print("\n📊 Classification Breakdown:")
            categories = {}
            for email_result in results['results']:
                classification = email_result.get('classification', {})
                category = classification.get('category', 'Unknown')
                categories[category] = categories.get(category, 0) + 1
            
            for category, count in sorted(categories.items()):
                print(f"   - {category}: {count}")
        
        print("\n" + "=" * 80)

    def save_results(self, results: Dict[str, Any], output_dir: str = "results") -> str:
        """
        Save processing results to JSON file (local backup).
        Note: Results are also saved to blob storage in structured format per email.
        
        Args:
            results: Processing results dictionary
            output_dir: Directory to save results
            
        Returns:
            Path to saved results file
        """
        try:
            os.makedirs(output_dir, exist_ok=True)
            
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"email_processing_{timestamp}.json"
            filepath = os.path.join(output_dir, filename)
            
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(results, f, indent=2, ensure_ascii=False)
            
            print(f"\n💾 Local results backup saved to: {filepath}")
            print(f"   (Individual results also saved to blob storage in structured format)")
            return filepath
            
        except Exception as e:
            print(f"⚠️  Failed to save local results backup: {e}")
            return None

    def save_extractions(self, results: Dict[str, Any], output_dir: str = "extracted_documents"):
        """
        Save all extracted markdown documents to files.
        
        Args:
            results: Processing results dictionary
            output_dir: Directory to save markdown files
        """
        try:
            os.makedirs(output_dir, exist_ok=True)
            saved_count = 0
            
            for email_result in results.get('results', []):
                for extraction in email_result.get('extractions', []):
                    if extraction.get('success'):
                        path = self.extractor_agent.save_markdown(extraction, output_dir)
                        if path:
                            saved_count += 1
            
            if saved_count > 0:
                print(f"\n💾 Saved {saved_count} markdown document(s) to: {output_dir}")
            
        except Exception as e:
            print(f"⚠️  Failed to save markdown documents: {e}")

    def cleanup(self):
        """Clean up all agent resources."""
        print("\n🧹 Cleaning up agents...")
        try:
            self.classifier_agent.cleanup()
            print("✅ Cleanup complete")
        except Exception as e:
            print(f"⚠️  Cleanup warning: {e}")


if __name__ == "__main__":
    """Test the orchestrator."""
    import asyncio
    
    async def test_orchestrator():
        try:
            orchestrator = MailDocumentOrchestrator()
            
            # Process emails
            results = await orchestrator.process_emails(
                max_emails=5,
                unread_only=False,
                extract_documents=True
            )
            
            # Save results
            orchestrator.save_results(results)
            orchestrator.save_extractions(results)
            
            # Cleanup
            orchestrator.cleanup()
            
        except Exception as e:
            print(f"❌ Test failed: {e}")
            import traceback
            traceback.print_exc()
    
    asyncio.run(test_orchestrator())
