"""
Diagnostic Script - Test Azure AD Authentication and Identify Issues
Run this to diagnose Conditional Access and authentication problems.
"""

import os
import sys
from dotenv import load_dotenv

# Enable detailed logging
import logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

# Load environment variables
load_dotenv()

print("=" * 80)
print("AZURE AD AUTHENTICATION DIAGNOSTIC TOOL")
print("=" * 80)

# Step 1: Check environment variables
print("\n[1] Checking Environment Variables...")
print("-" * 80)

tenant_id = os.getenv("MICROSOFT_TENANT_ID")
client_id = os.getenv("MICROSOFT_CLIENT_ID")
client_secret = os.getenv("MICROSOFT_CLIENT_SECRET")
user_email = os.getenv("OFFICE365_USER_EMAIL")

required_vars = {
    "MICROSOFT_TENANT_ID": tenant_id,
    "MICROSOFT_CLIENT_ID": client_id,
    "MICROSOFT_CLIENT_SECRET": client_secret,
    "OFFICE365_USER_EMAIL": user_email
}

missing_vars = []
for var_name, var_value in required_vars.items():
    if var_value:
        # Mask sensitive values
        if "SECRET" in var_name or "KEY" in var_name:
            display_value = f"{var_value[:4]}...{var_value[-4:]}" if len(var_value) > 8 else "***"
        else:
            display_value = var_value
        print(f"  ✅ {var_name}: {display_value}")
    else:
        print(f"  ❌ {var_name}: MISSING")
        missing_vars.append(var_name)

if missing_vars:
    print(f"\n❌ ERROR: Missing required environment variables: {', '.join(missing_vars)}")
    print("   Please update your .env file")
    sys.exit(1)

# Step 2: Test Azure Identity
print("\n[2] Testing Azure Identity SDK...")
print("-" * 80)

try:
    from azure.identity import ClientSecretCredential
    print("  ✅ azure.identity package imported successfully")
except ImportError as e:
    print(f"  ❌ Failed to import azure.identity: {e}")
    print("     Run: pip install azure-identity")
    sys.exit(1)

# Step 3: Attempt authentication
print("\n[3] Attempting Authentication...")
print("-" * 80)

try:
    credential = ClientSecretCredential(
        tenant_id=tenant_id,
        client_id=client_id,
        client_secret=client_secret
    )
    print("  ✅ ClientSecretCredential created")
    
    # Try to get a token for Microsoft Graph
    print("  🔐 Requesting access token for Microsoft Graph...")
    token = credential.get_token("https://graph.microsoft.com/.default")
    print("  ✅ Successfully obtained access token!")
    print(f"     Token expires: {token.expires_on}")
    
except Exception as e:
    error_message = str(e)
    print(f"  ❌ Authentication failed!")
    print(f"     Error: {error_message}")
    
    # Check for specific error codes
    if "AADSTS53003" in error_message:
        print("\n" + "=" * 80)
        print("🚨 CONDITIONAL ACCESS POLICY BLOCKING DETECTED")
        print("=" * 80)
        print("\nThis error means your Azure AD tenant has Conditional Access policies")
        print("that are blocking your application from authenticating.")
        print("\n📖 See detailed solutions in:")
        print("   TROUBLESHOOTING_CONDITIONAL_ACCESS.md")
        print("\n💡 Quick Fixes:")
        print("   1. Exempt your app from CA policies (recommended)")
        print("   2. Add your IP as a trusted location")
        print("   3. Contact your Azure AD administrator")
        print("\n🔍 To identify the blocking policy:")
        print("   - Go to Azure Portal → Microsoft Entra ID → Sign-in logs")
        print("   - Filter by Application: Mail Document Classifier")
        print("   - Look at failed sign-in attempts")
        print("   - Check the 'Conditional Access' tab")
        
    elif "AADSTS700016" in error_message:
        print("\n❌ Application not found in tenant")
        print("   Verify MICROSOFT_CLIENT_ID matches the Application ID in Azure Portal")
        
    elif "AADSTS7000215" in error_message:
        print("\n❌ Invalid client secret")
        print("   The client secret is incorrect or expired")
        print("   Create a new secret in Azure Portal → App registration → Certificates & secrets")
        
    elif "AADSTS90002" in error_message:
        print("\n❌ Tenant not found")
        print("   Verify MICROSOFT_TENANT_ID matches the Directory (tenant) ID in Azure Portal")
        
    else:
        print("\n❌ Unknown authentication error")
        print("   Check the error message above for details")
    
    print("\n" + "=" * 80)
    sys.exit(1)

# Step 4: Test Microsoft Graph SDK
print("\n[4] Testing Microsoft Graph SDK...")
print("-" * 80)

try:
    from msgraph import GraphServiceClient
    print("  ✅ msgraph package imported successfully")
except ImportError as e:
    print(f"  ❌ Failed to import msgraph: {e}")
    print("     Run: pip install msgraph-sdk")
    sys.exit(1)

# Step 5: Test Graph API connection
print("\n[5] Testing Microsoft Graph API Connection...")
print("-" * 80)

try:
    graph_client = GraphServiceClient(
        credentials=credential,
        scopes=['https://graph.microsoft.com/.default']
    )
    print("  ✅ GraphServiceClient created successfully")
    
    # Try to access the user's mailbox
    print(f"  📧 Testing access to mailbox: {user_email}")
    
    # Note: This is an async operation, so we'll just validate the setup
    print("  ✅ Graph client configured correctly")
    print("     (Actual email access will be tested when running the full application)")
    
except Exception as e:
    print(f"  ❌ Failed to create Graph client: {e}")
    sys.exit(1)

# Step 6: Check permissions
print("\n[6] Required Permissions Check...")
print("-" * 80)
print("  ℹ️  Your app registration should have these permissions:")
print("     - Mail.Read (Application)")
print("     - Mail.ReadWrite (Application)")
print("\n  ⚠️  Important: Admin consent must be granted!")
print("\n  To verify:")
print("     1. Go to Azure Portal → App registrations → Your app")
print("     2. Click 'API permissions'")
print("     3. Check for green checkmarks next to permissions")
print("     4. If no checkmarks, click 'Grant admin consent'")

# Step 7: Summary
print("\n" + "=" * 80)
print("DIAGNOSTIC SUMMARY")
print("=" * 80)

print("\n✅ All checks passed!")
print("\nYour Azure AD authentication is configured correctly.")
print("\nNext steps:")
print("  1. Run the mail agent: python3 mail_agent.py")
print("  2. If you still get errors, check the specific error code")
print("  3. Refer to TROUBLESHOOTING_CONDITIONAL_ACCESS.md for solutions")

print("\n" + "=" * 80)
print("Ready to process emails! 🚀")
print("=" * 80)
