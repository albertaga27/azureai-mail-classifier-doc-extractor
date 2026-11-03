#!/usr/bin/env python3
"""
Automated testing script for the email classifier
Tests all synthetic investment banking documents in local_input/
"""

import os
import sys
import json
from datetime import datetime
from pathlib import Path

# Add parent directory to path to import classifier_agent
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from classifier_agent import ClassifierAgent


def load_test_document(filepath):
    """Load a test document and return its content"""
    with open(filepath, 'r', encoding='utf-8') as f:
        return f.read()


def run_test(classifier, test_name, subject, body, filepath, expected_category):
    """Run a single test case"""
    print(f"\n{'=' * 75}")
    print(f"TEST: {test_name}")
    print(f"{'=' * 75}")
    print(f"\n📄 File: {filepath}")
    print(f"📧 Subject: {subject}")
    print(f"🎯 Expected Category: {expected_category}")
    print(f"\n{'─' * 75}")
    
    # Create email data structure
    email_data = {
        "subject": subject,
        "body": body,
        "from": "test@bank.synthetic.invalid",
        "received_date": datetime.now().isoformat()
    }
    
    # Classify the email
    print("\n🔍 Classifying...")
    result = classifier.classify_email(email_data)
    
    # Display results
    print(f"\n✅ CLASSIFICATION RESULTS:")
    print(f"   Category: {result['category']}")
    print(f"   Confidence: {result['confidence']}%")
    print(f"\n💭 Reasoning:")
    print(f"   {result['reasoning']}")
    
    # Check if classification matches expected
    if result['category'].lower() == expected_category.lower():
        print(f"\n✓ SUCCESS: Classification matches expected category!")
        return True, result
    else:
        print(f"\n✗ MISMATCH: Expected '{expected_category}' but got '{result['category']}'")
        return False, result


def main():
    print("""
╔═══════════════════════════════════════════════════════════════════════╗
║          MAIL DOCUMENT CLASSIFIER - AUTOMATED TESTING                 ║
║          Testing Synthetic Investment Banking Documents               ║
╚═══════════════════════════════════════════════════════════════════════╝
    """)
    
    # Initialize classifier
    print("🔧 Initializing email classifier...")
    try:
        classifier = ClassifierAgent()
        print("✓ Classifier initialized successfully\n")
    except Exception as e:
        print(f"✗ Failed to initialize classifier: {e}")
        return 1
    
    # Test cases
    test_cases = [
        {
            "name": "Corporate Action - Tender Offer Instruction",
            "file": "local_input/corporate_action_buy_instruction.txt",
            "subject": "Corporate Action Notice - Mandatory Tender Offer",
            "body": """Please review the attached corporate action notice for Synthetic Technology Issuer (DEMO-TKO).

This is a mandatory tender offer requiring your instruction by November 10, 2025. The offer price of $127.50 per share represents a 22.5% premium over the current market price.

Please submit your election (TENDER or RETAIN) via the online portal or by contacting the Corporate Actions Desk.

Best regards,
Corporate Actions Team
corporateactions@bank.synthetic.invalid""",
            "expected": "Corporate Actions"
        },
        {
            "name": "Dividend Payment Notice",
            "file": "local_input/dividend_payout_recap.txt",
            "subject": "Dividend Payment Notice - Synthetic Energy Issuer LP (DEMO-GEP)",
            "body": """Your quarterly dividend payment notice for Synthetic Energy Issuer LP is attached.

Dividend Details:
- Units Held: 4,850
- Dividend Rate: $0.68 per unit
- Net Payment: $3,295.50
- Payment Date: November 15, 2025

The dividend will be deposited via ACH to your registered bank account.

Best regards,
Dividend Processing Team
dividends@bank.synthetic.invalid""",
            "expected": "Dividend Notice"
        },
        {
            "name": "Quarterly Account Statement",
            "file": "local_input/account_statement_two_portfolios.txt",
            "subject": "Quarterly Account Statement - October 2025",
            "body": """Your quarterly account statement for the period October 1-31, 2025 is attached.

Account Summary:
- Total Portfolio Value: $5,187,429.33
- Growth Portfolio: $2,985,723.15
- Income Portfolio: $2,201,706.18
- Quarter Return: +7.8%

Please review the attached detailed statement for complete position information, transactions, and performance metrics.

Best regards,
Client Services Team
clientservices@bank.synthetic.invalid""",
            "expected": "Account Statement"
        }
    ]
    
    # Run all tests
    results = []
    passed = 0
    failed = 0
    
    for i, test_case in enumerate(test_cases, 1):
        # Load the test document
        if os.path.exists(test_case["file"]):
            document_content = load_test_document(test_case["file"])
            # Append document content to body
            full_body = test_case["body"] + "\n\n--- ATTACHMENT CONTENT ---\n\n" + document_content
        else:
            full_body = test_case["body"]
            print(f"⚠️  Warning: Test file {test_case['file']} not found, using email body only")
        
        # Run the test
        success, result = run_test(
            classifier,
            test_case["name"],
            test_case["subject"],
            full_body,
            test_case["file"],
            test_case["expected"]
        )
        
        if success:
            passed += 1
        else:
            failed += 1
        
        results.append({
            "test_name": test_case["name"],
            "expected": test_case["expected"],
            "actual": result["category"],
            "confidence": result["confidence"],
            "reasoning": result["reasoning"],
            "success": success
        })
    
    # Print summary
    print(f"\n\n{'=' * 75}")
    print("TEST SUMMARY")
    print(f"{'=' * 75}")
    print(f"\n✓ Passed: {passed}/{len(test_cases)}")
    print(f"✗ Failed: {failed}/{len(test_cases)}")
    
    if passed == len(test_cases):
        print(f"\n🎉 All tests passed!")
    else:
        print(f"\n⚠️  {failed} test(s) failed")
    
    # Save results to JSON
    results_dir = Path("results")
    results_dir.mkdir(exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    results_file = results_dir / f"test_results_{timestamp}.json"
    
    with open(results_file, 'w', encoding='utf-8') as f:
        json.dump({
            "timestamp": datetime.now().isoformat(),
            "total_tests": len(test_cases),
            "passed": passed,
            "failed": failed,
            "results": results
        }, f, indent=2)
    
    print(f"\n📊 Detailed results saved to: {results_file}")
    
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
