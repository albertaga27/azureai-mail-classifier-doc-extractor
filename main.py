"""
Main Entry Point - Mail Document Classifier Multi-Agent System
Provides CLI interface and continuous monitoring mode for email processing.
"""

import os
import sys
import asyncio
import argparse
from datetime import datetime
from typing import Optional, Dict, Any, List
from dotenv import load_dotenv
from pathlib import Path

from orchestrator import MailDocumentOrchestrator

# Load environment variables
load_dotenv()


class EmailProcessorApp:
    """
    Main application for the Mail Document Classifier.
    Provides both one-time processing and continuous monitoring modes.
    """

    def __init__(self):
        """Initialize the application."""
        self.orchestrator = None
        self.poll_interval = int(os.getenv("EMAIL_POLL_INTERVAL", "60"))

    def create_local_email_data(self) -> Dict[str, Any]:
        """
        Create email data from user input for local file processing.
        
        Returns:
            Email data dictionary compatible with orchestrator
        """
        print("\n" + "=" * 80)
        print("LOCAL FILE PROCESSING MODE")
        print("=" * 80)
        print("\nPlease provide email information:")
        print("-" * 80)
        
        # Get email subject
        subject = input("\n📧 Email Subject: ").strip()
        if not subject:
            subject = "Test Email"
        
        # Get email body
        print("\n📝 Email Body (press Enter twice when done):")
        body_lines = []
        empty_count = 0
        while empty_count < 2:
            line = input()
            if line.strip() == "":
                empty_count += 1
            else:
                empty_count = 0
                body_lines.append(line)
        body = "\n".join(body_lines).strip()
        if not body:
            body = "No body content provided."
        
        # Get sender email (optional)
        from_email = input("\n👤 From Email (optional, press Enter to skip): ").strip()
        if not from_email:
            from_email = "local@test.com"
        
        # Get attachment paths
        print("\n📎 Attachment File Paths (relative to current folder)")
        print("   Enter one path per line, press Enter on empty line when done:")
        
        attachments = []
        attachment_count = 1
        
        while True:
            path_input = input(f"   Attachment {attachment_count} (or press Enter to finish): ").strip()
            
            if not path_input:
                break
            
            # Convert to Path object and resolve
            file_path = Path(path_input)
            
            # Check if file exists
            if not file_path.exists():
                print(f"   ⚠️  File not found: {file_path}")
                retry = input("   Try again? (y/n): ").strip().lower()
                if retry != 'y':
                    continue
                else:
                    continue
            
            if not file_path.is_file():
                print(f"   ⚠️  Path is not a file: {file_path}")
                continue
            
            # Read file content
            try:
                with open(file_path, 'rb') as f:
                    content = f.read()
                
                # Create attachment data
                attachment_data = {
                    "filename": file_path.name,
                    "content_type": self._get_content_type(file_path.name),
                    "size": len(content),
                    "blob_url": file_path.absolute().as_uri(),  # Use file:// URI
                    "blob_path": str(file_path),
                    "local_path": str(file_path.absolute()),
                    "content_bytes": content  # Store actual content for local processing
                }
                
                attachments.append(attachment_data)
                print(f"   ✅ Added: {file_path.name} ({len(content)} bytes)")
                attachment_count += 1
                
            except Exception as e:
                print(f"   ❌ Error reading file: {e}")
        
        # Create email data structure
        email_data = {
            "id": f"local-{datetime.now().strftime('%Y%m%d%H%M%S')}",
            "subject": subject,
            "from": from_email,
            "received_time": str(datetime.now()),
            "body": body,
            "has_attachments": len(attachments) > 0,
            "attachments": attachments
        }
        
        # Summary
        print("\n" + "-" * 80)
        print("📋 Email Summary:")
        print(f"   Subject: {subject}")
        print(f"   From: {from_email}")
        print(f"   Body: {len(body)} characters")
        print(f"   Attachments: {len(attachments)}")
        for att in attachments:
            print(f"      - {att['filename']} ({att['size']} bytes)")
        print("-" * 80)
        
        confirm = input("\n✅ Proceed with this email? (y/n): ").strip().lower()
        if confirm != 'y':
            print("❌ Cancelled by user")
            sys.exit(0)
        
        return email_data

    def _get_content_type(self, filename: str) -> str:
        """Get MIME type based on file extension."""
        extension = filename.lower().split('.')[-1] if '.' in filename else ''
        
        content_types = {
            'pdf': 'application/pdf',
            'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            'doc': 'application/msword',
            'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'xls': 'application/vnd.ms-excel',
            'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
            'ppt': 'application/vnd.ms-powerpoint',
            'txt': 'text/plain',
            'jpg': 'image/jpeg',
            'jpeg': 'image/jpeg',
            'png': 'image/png',
            'gif': 'image/gif',
            'bmp': 'image/bmp',
            'tiff': 'image/tiff',
            'html': 'text/html',
            'htm': 'text/html',
        }
        
        return content_types.get(extension, 'application/octet-stream')

    async def run_once(
        self, 
        max_emails: int = 10, 
        unread_only: bool = True,
        extract_documents: bool = True,
        save_results: bool = True,
        skip_mailbox: bool = False
    ):
        """
        Process emails once and exit.
        
        Args:
            max_emails: Maximum number of emails to process
            unread_only: Only process unread emails
            extract_documents: Whether to extract document content
            save_results: Whether to save results to files
            skip_mailbox: Skip mailbox and use local file input
        """
        print("\n" + "=" * 80)
        if skip_mailbox:
            print("MAIL DOCUMENT CLASSIFIER - LOCAL FILE PROCESSING")
        else:
            print("MAIL DOCUMENT CLASSIFIER - ONE-TIME PROCESSING")
        print("=" * 80)
        
        try:
            # Handle local file processing
            if skip_mailbox:
                # Get email data from user input
                email_data = self.create_local_email_data()
                
                # Initialize only the agents we need (not mail agent)
                from classifier_agent import ClassifierAgent
                from extractor_agent import DocumentExtractorAgent
                
                print("\n" + "=" * 80)
                print("PROCESSING LOCAL EMAIL DATA")
                print("=" * 80)
                
                # Create results structure
                start_time = datetime.now()
                results = {
                    "start_time": str(start_time),
                    "end_time": None,
                    "duration_seconds": None,
                    "mode": "local_file_processing",
                    "emails_processed": 1,
                    "emails_classified": 0,
                    "documents_extracted": 0,
                    "results": []
                }
                
                email_result = {
                    "email_id": email_data["id"],
                    "email_subject": email_data["subject"],
                    "email_from": email_data["from"],
                    "received_time": email_data["received_time"],
                    "classification": None,
                    "extractions": []
                }
                
                # STEP 1: Classify the email
                print("\n" + "-" * 80)
                print("STEP 1: CLASSIFIER AGENT - Classifying email")
                print("-" * 80)
                
                try:
                    classifier = ClassifierAgent()
                    classification = classifier.classify_email(email_data)
                    email_result["classification"] = classification
                    results["emails_classified"] = 1
                    
                    print(f"\n✅ Classification complete:")
                    print(f"   Category: {classification['category']}")
                    print(f"   Confidence: {classification['confidence']}%")
                    print(f"   Reasoning: {classification['reasoning']}")
                    
                except Exception as e:
                    print(f"   ⚠️  Classification failed: {e}")
                    email_result["classification"] = {"error": str(e)}
                
                # STEP 2: Extract documents
                if extract_documents and email_data.get('attachments'):
                    print("\n" + "-" * 80)
                    print("STEP 2: DOCUMENT EXTRACTOR AGENT - Extracting documents")
                    print("-" * 80)
                    
                    try:
                        extractor = DocumentExtractorAgent()
                        
                        # For local files, we need to handle them differently
                        for attachment in email_data['attachments']:
                            # Use local file path
                            if 'local_path' in attachment:
                                # Create a file:// URL for Document Intelligence
                                print(f"\n   📄 Processing: {attachment['filename']}")
                                print(f"      Note: Local file processing")
                                
                                extraction_result = {
                                    "filename": attachment['filename'],
                                    "success": True,
                                    "note": "Local file - extraction skipped in demo mode",
                                    "local_path": attachment['local_path'],
                                    "markdown": f"# {attachment['filename']}\n\nLocal file: {attachment['local_path']}\n\nDocument extraction requires Azure Document Intelligence with accessible blob storage or public URL."
                                }
                                
                                email_result["extractions"].append(extraction_result)
                                results["documents_extracted"] += 1
                        
                        print(f"\n✅ Document processing complete")
                        
                    except Exception as e:
                        print(f"   ⚠️  Document extraction failed: {e}")
                        email_result["extractions"] = [{"error": str(e)}]
                else:
                    print("\n⏭️  Skipping document extraction")
                
                # Add result
                results["results"].append(email_result)
                
                # Calculate duration
                end_time = datetime.now()
                duration = (end_time - start_time).total_seconds()
                results["end_time"] = str(end_time)
                results["duration_seconds"] = round(duration, 2)
                
                # Summary
                print("\n" + "=" * 80)
                print("LOCAL PROCESSING SUMMARY")
                print("=" * 80)
                print(f"Duration: {results['duration_seconds']} seconds")
                print(f"Classification: {email_result['classification']['category']}")
                print(f"Confidence: {email_result['classification']['confidence']}%")
                print(f"Documents processed: {len(email_result['extractions'])}")
                print("=" * 80)
                
                # Save results if requested
                if save_results:
                    output_dir = "results"
                    os.makedirs(output_dir, exist_ok=True)
                    
                    import json
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    filename = f"local_processing_{timestamp}.json"
                    filepath = os.path.join(output_dir, filename)
                    
                    with open(filepath, 'w', encoding='utf-8') as f:
                        json.dump(results, f, indent=2, ensure_ascii=False)
                    
                    print(f"\n💾 Results saved to: {filepath}")
                
                print("\n✅ Local processing complete!")
                return results
            
            else:
                # Original mailbox processing
                # Initialize orchestrator
                self.orchestrator = MailDocumentOrchestrator()
                
                # Process emails
                results = await self.orchestrator.process_emails(
                    max_emails=max_emails,
                    unread_only=unread_only,
                    extract_documents=extract_documents
                )
                
                # Save results if requested
                if save_results:
                    self.orchestrator.save_results(results)
                    if extract_documents:
                        self.orchestrator.save_extractions(results)
                
                # Cleanup
                self.orchestrator.cleanup()
                
                print("\n✅ Processing complete!")
                return results
            
        except KeyboardInterrupt:
            print("\n\n⚠️  Processing interrupted by user")
            if self.orchestrator:
                self.orchestrator.cleanup()
            sys.exit(0)
            
        except Exception as e:
            print(f"\n❌ Error: {e}")
            if self.orchestrator:
                self.orchestrator.cleanup()
            sys.exit(1)

    async def run_continuous(
        self, 
        max_emails_per_batch: int = 10,
        extract_documents: bool = True,
        save_results: bool = True
    ):
        """
        Continuously monitor and process emails.
        
        Args:
            max_emails_per_batch: Maximum emails to process per batch
            extract_documents: Whether to extract document content
            save_results: Whether to save results to files
        """
        print("\n" + "=" * 80)
        print("MAIL DOCUMENT CLASSIFIER - CONTINUOUS MONITORING MODE")
        print("=" * 80)
        print(f"\nPolling interval: {self.poll_interval} seconds")
        print("Press Ctrl+C to stop\n")
        
        try:
            # Initialize orchestrator
            self.orchestrator = MailDocumentOrchestrator()
            
            batch_number = 0
            
            while True:
                batch_number += 1
                
                print("\n" + "=" * 80)
                print(f"BATCH #{batch_number} - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                print("=" * 80)
                
                try:
                    # Process emails
                    results = await self.orchestrator.process_emails(
                        max_emails=max_emails_per_batch,
                        unread_only=True,  # Only process unread in continuous mode
                        extract_documents=extract_documents
                    )
                    
                    # Save results if requested
                    if save_results and results.get('emails_processed', 0) > 0:
                        self.orchestrator.save_results(results)
                        if extract_documents:
                            self.orchestrator.save_extractions(results)
                    
                except Exception as e:
                    print(f"\n⚠️  Batch processing error: {e}")
                
                # Wait before next poll
                print(f"\n⏳ Waiting {self.poll_interval} seconds until next check...")
                await asyncio.sleep(self.poll_interval)
                
        except KeyboardInterrupt:
            print("\n\n⚠️  Monitoring stopped by user")
            if self.orchestrator:
                self.orchestrator.cleanup()
            print("✅ Shutdown complete")
            sys.exit(0)
            
        except Exception as e:
            print(f"\n❌ Fatal error: {e}")
            if self.orchestrator:
                self.orchestrator.cleanup()
            sys.exit(1)


def main():
    """Main entry point with CLI argument parsing."""
    parser = argparse.ArgumentParser(
        description="Mail Document Classifier - Multi-Agent Email Processing System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Process up to 5 unread emails once
  python main.py --max-emails 5
  
  # Process all emails (including read ones)
  python main.py --all
  
  # Continuous monitoring mode
  python main.py --continuous
  
  # Process without document extraction
  python main.py --no-extract
  
  # Process without saving results
  python main.py --no-save
  
  # Local file processing (skip Office 365 mailbox)
  python main.py --skip-mailbox
  python main.py --skip-mailbox --no-extract
        """
    )
    
    parser.add_argument(
        '--continuous', '-c',
        action='store_true',
        help='Run in continuous monitoring mode'
    )
    
    parser.add_argument(
        '--max-emails', '-m',
        type=int,
        default=10,
        help='Maximum number of emails to process per batch (default: 10)'
    )
    
    parser.add_argument(
        '--all', '-a',
        action='store_true',
        help='Process all emails (including already read ones)'
    )
    
    parser.add_argument(
        '--no-extract',
        action='store_true',
        help='Skip document extraction step'
    )
    
    parser.add_argument(
        '--no-save',
        action='store_true',
        help='Do not save results to files'
    )
    
    parser.add_argument(
        '--skip-mailbox',
        action='store_true',
        help='Skip Office 365 mailbox and process local files instead (prompts for email details and file paths)'
    )
    
    args = parser.parse_args()
    
    # Validate arguments
    if args.continuous and args.skip_mailbox:
        print("❌ Error: --continuous and --skip-mailbox cannot be used together")
        print("   Local file processing only supports one-time processing mode")
        sys.exit(1)
    
    # Create app instance
    app = EmailProcessorApp()
    
    # Run in appropriate mode
    try:
        if args.continuous:
            asyncio.run(app.run_continuous(
                max_emails_per_batch=args.max_emails,
                extract_documents=not args.no_extract,
                save_results=not args.no_save
            ))
        else:
            asyncio.run(app.run_once(
                max_emails=args.max_emails,
                unread_only=not args.all,
                extract_documents=not args.no_extract,
                save_results=not args.no_save,
                skip_mailbox=args.skip_mailbox
            ))
    except Exception as e:
        print(f"\n❌ Application error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
