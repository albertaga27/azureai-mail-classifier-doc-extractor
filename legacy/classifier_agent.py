"""
Classifier Agent - Uses Azure OpenAI to classify emails based on content.
Classifies emails into predefined categories based on subject, body, and attachment names.
"""

import os
import json
from typing import Dict, Any, List, Optional
from dotenv import load_dotenv

from openai import AzureOpenAI

# Load environment variables
load_dotenv()


class ClassifierAgent:
    """
    Classifier Agent that uses Azure OpenAI to classify emails
    into predefined categories based on their content.
    """

    def __init__(self):
        """Initialize Classifier Agent with Azure OpenAI."""
        self.azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
        self.api_key = os.getenv("AZURE_OPENAI_API_KEY")
        self.deployment_name = os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME")
        
        if not all([self.azure_endpoint, self.api_key, self.deployment_name]):
            raise ValueError(
                "Missing required environment variables: "
                "AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, AZURE_OPENAI_DEPLOYMENT_NAME"
            )
        
        # Get classification labels from environment
        labels_str = os.getenv("CLASSIFICATION_LABELS", 
                               "Invoice,Contract,Report,Support Ticket,General Correspondence")
        self.classification_labels = [label.strip() for label in labels_str.split(",")]
        
        # Initialize Azure OpenAI client
        self.client = AzureOpenAI(
            azure_endpoint=self.azure_endpoint,
            api_key=self.api_key,
            api_version="2024-08-01-preview"
        )
        
        # Build system instructions
        self.system_instructions = self._build_system_instructions()
        
        print(f"✅ Classifier Agent initialized")
        print(f"   Azure OpenAI Endpoint: {self.azure_endpoint}")
        print(f"   Deployment: {self.deployment_name}")
        print(f"   Classification categories: {len(self.classification_labels)}")

    def _build_system_instructions(self) -> str:
        """Build system instructions for the classifier."""
        labels_list = "\n".join([f"- {label}" for label in self.classification_labels])
        
        return f"""You are an expert email classification agent.

Your task is to analyze emails and classify them into ONE of the following categories:
{labels_list}

Classification Guidelines:
1. Analyze the email subject, body content, and attachment names
2. Consider keywords, context, and intent
3. Choose the MOST APPROPRIATE single category
4. If uncertain, choose the closest match or use "General Correspondence"
5. Provide a confidence score (0-100) and brief reasoning

Response Format:
Return your classification in this exact JSON format:
{{
    "category": "Selected Category Name",
    "confidence": 85,
    "reasoning": "Brief explanation of why this category was chosen",
    "keywords": ["key", "words", "that", "influenced", "decision"]
}}

Be consistent, accurate, and provide clear reasoning for your classifications."""

    def classify_email(self, email_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Classify an email using Azure OpenAI.
        
        Args:
            email_data: Dictionary containing email information
                       (subject, body, attachments, etc.)
        
        Returns:
            Classification result dictionary
        """
        try:
            print(f"\n🔍 Classifying email: {email_data.get('subject', 'No subject')}")
            
            # Prepare classification prompt
            user_prompt = self._build_classification_prompt(email_data)
            
            # Call Azure OpenAI
            response = self.client.chat.completions.create(
                model=self.deployment_name,
                messages=[
                    {"role": "system", "content": self.system_instructions},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.1,  # Lower temperature for more consistent classifications
                max_tokens=500,
                response_format={"type": "json_object"}  # Ensure JSON response
            )
            
            # Extract and parse the response
            classification_result = self._parse_classification_response(response)
            
            print(f"   ✅ Classification: {classification_result['category']} "
                  f"(confidence: {classification_result['confidence']}%)")
            
            return classification_result
            
        except Exception as e:
            print(f"   ❌ Classification error: {e}")
            # Return default classification on error
            return {
                "category": "Unclassified",
                "confidence": 0,
                "reasoning": f"Error during classification: {str(e)}",
                "keywords": [],
                "error": str(e)
            }

    def _parse_classification_response(self, response) -> Dict[str, Any]:
        """Parse the classification response from Azure OpenAI."""
        try:
            # Get the response content
            response_text = response.choices[0].message.content
            
            # Parse JSON response
            result = json.loads(response_text)
            
            # Validate and normalize the response
            if 'category' in result:
                # Ensure all expected fields exist
                result.setdefault('confidence', 50)
                result.setdefault('reasoning', 'No reasoning provided')
                result.setdefault('keywords', [])
                return result
            else:
                # If category missing, try to find it in the text
                for label in self.classification_labels:
                    if label.lower() in response_text.lower():
                        return {
                            "category": label,
                            "confidence": 50,
                            "reasoning": "Category extracted from response text",
                            "keywords": []
                        }
                
                # Default fallback
                return {
                    "category": "Unclassified",
                    "confidence": 30,
                    "reasoning": "Could not parse valid category from response",
                    "keywords": []
                }
                
        except json.JSONDecodeError as e:
            print(f"   ⚠️  JSON parsing error: {e}")
            return {
                "category": "Unclassified",
                "confidence": 0,
                "reasoning": f"Failed to parse JSON response: {str(e)}",
                "keywords": []
            }
        except Exception as e:
            print(f"   ⚠️  Response parsing error: {e}")
            return {
                "category": "Unclassified",
                "confidence": 0,
                "reasoning": f"Error parsing response: {str(e)}",
                "keywords": []
            }

    def _build_classification_prompt(self, email_data: Dict[str, Any]) -> str:
        """Build the classification prompt from email data."""
        subject = email_data.get('subject', '(No subject)')
        body = email_data.get('body', '(No body content)')
        attachments = email_data.get('attachments', [])
        
        # Truncate body if too long (keep first 2000 characters)
        if len(body) > 2000:
            body = body[:2000] + "...(truncated)"
        
        # Build attachment info
        attachment_info = ""
        if attachments:
            attachment_names = [att.get('filename', 'unknown') for att in attachments]
            attachment_info = f"\n\nAttachments ({len(attachments)}):\n" + "\n".join(
                [f"- {name}" for name in attachment_names]
            )
        
        prompt = f"""Please classify the following email:

Subject: {subject}

From: {email_data.get('from', 'Unknown')}

Body:
{body}
{attachment_info}

Provide your classification in the specified JSON format."""

        return prompt

    def classify_batch(self, emails: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Classify multiple emails.
        
        Args:
            emails: List of email data dictionaries
            
        Returns:
            List of classification results
        """
        results = []
        
        for email in emails:
            classification = self.classify_email(email)
            results.append({
                "email_id": email.get('id'),
                "email_subject": email.get('subject'),
                "classification": classification
            })
        
        return results

    def cleanup(self):
        """Clean up resources."""
        print("✅ Classifier Agent cleanup completed")


if __name__ == "__main__":
    """Test the Classifier Agent."""
    
    # Test data
    test_email = {
        "id": "test-001",
        "subject": "Invoice #12345 - Payment Due",
        "from": "accounting@synthetic.invalid",
        "body": "Please find attached invoice #12345 for services rendered. Payment is due within 30 days.",
        "attachments": [
            {"filename": "invoice_12345.pdf", "size": 50000}
        ]
    }
    
    try:
        agent = ClassifierAgent()
        result = agent.classify_email(test_email)
        
        print("\n📊 Classification Result:")
        print(f"   Category: {result['category']}")
        print(f"   Confidence: {result['confidence']}%")
        print(f"   Reasoning: {result['reasoning']}")
        print(f"   Keywords: {', '.join(result.get('keywords', []))}")
        
        agent.cleanup()
        
    except Exception as e:
        print(f"❌ Test failed: {e}")
