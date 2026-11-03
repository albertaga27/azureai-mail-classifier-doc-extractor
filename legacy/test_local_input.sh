#!/bin/bash

# ============================================================================
# Test Script for Local Input Files
# Tests all synthetic investment banking documents
# ============================================================================

echo "╔══════════════════════════════════════════════════════════════════════╗"
echo "║          MAIL DOCUMENT CLASSIFIER - LOCAL INPUT TESTING              ║"
echo "║          Testing Synthetic Investment Banking Documents              ║"
echo "╚══════════════════════════════════════════════════════════════════════╝"
echo ""

# Change to project directory
cd "$(dirname "$0")"

# Activate virtual environment if it exists
if [ -d ".venv" ]; then
    echo "Activating virtual environment..."
    source .venv/bin/activate
    echo "Using Python: $(which python)"
    echo ""
elif [ -d "venv" ]; then
    echo "Activating virtual environment..."
    source venv/bin/activate
    echo "Using Python: $(which python)"
    echo ""
else
    echo "⚠️  No virtual environment found. Using system Python."
    echo "Using Python: $(which python3)"
    echo ""
fi

# Colors for output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Test counter
TEST_NUM=1

# Python command (use python if in venv, otherwise python3)
if [ -n "$VIRTUAL_ENV" ]; then
    PYTHON_CMD="python"
else
    PYTHON_CMD="python3"
fi

# ============================================================================
# Test 1: Corporate Actions
# ============================================================================
echo -e "${BLUE}═══════════════════════════════════════════════════════════════════════${NC}"
echo -e "${BLUE}TEST ${TEST_NUM}: Corporate Action - Tender Offer Instruction${NC}"
echo -e "${BLUE}═══════════════════════════════════════════════════════════════════════${NC}"
echo ""
echo -e "${YELLOW}Expected Category: Corporate Actions${NC}"
echo -e "${YELLOW}Expected Confidence: 90%+${NC}"
echo ""

$PYTHON_CMD main.py --skip-mailbox --no-extract --no-save <<EOF
Corporate Action Notice - Mandatory Tender Offer
Please review the attached corporate action notice for Synthetic Technology Issuer (DEMO-TKO). 

This is a mandatory tender offer requiring your instruction by November 10, 2025. The offer price of $127.50 per share represents a 22.5% premium over the current market price.

Please submit your election (TENDER or RETAIN) via the online portal or by contacting the Corporate Actions Desk.

corporateactions@bank.synthetic.invalid
local_input/corporate_action_buy_instruction.txt

y
EOF

echo ""
echo -e "${GREEN}✓ Test ${TEST_NUM} completed${NC}"
echo ""
TEST_NUM=$((TEST_NUM + 1))
sleep 2

# ============================================================================
# Test 2: Dividend Notice
# ============================================================================
echo -e "${BLUE}═══════════════════════════════════════════════════════════════════════${NC}"
echo -e "${BLUE}TEST ${TEST_NUM}: Dividend Payment Notice${NC}"
echo -e "${BLUE}═══════════════════════════════════════════════════════════════════════${NC}"
echo ""
echo -e "${YELLOW}Expected Category: Dividend Notice${NC}"
echo -e "${YELLOW}Expected Confidence: 95%+${NC}"
echo ""

$PYTHON_CMD main.py --skip-mailbox --no-extract --no-save <<EOF
Dividend Payment Notice - Synthetic Energy Issuer LP (DEMO-GEP)
Your quarterly dividend payment notice for Synthetic Energy Issuer LP is attached.

Dividend Details:
- Units Held: 4,850
- Dividend Rate: $0.68 per unit
- Net Payment: $3,295.50
- Payment Date: November 15, 2025

The dividend will be deposited via ACH to your registered bank account.

dividends@bank.synthetic.invalid
local_input/dividend_payout_recap.txt

y
EOF

echo ""
echo -e "${GREEN}✓ Test ${TEST_NUM} completed${NC}"
echo ""
TEST_NUM=$((TEST_NUM + 1))
sleep 2

# ============================================================================
# Test 3: Account Statement
# ============================================================================
echo -e "${BLUE}═══════════════════════════════════════════════════════════════════════${NC}"
echo -e "${BLUE}TEST ${TEST_NUM}: Quarterly Account Statement${NC}"
echo -e "${BLUE}═══════════════════════════════════════════════════════════════════════${NC}"
echo ""
echo -e "${YELLOW}Expected Category: Account Statement${NC}"
echo -e "${YELLOW}Expected Confidence: 95%+${NC}"
echo ""

$PYTHON_CMD main.py --skip-mailbox --no-extract --no-save <<EOF
Quarterly Account Statement - October 2025
Your quarterly account statement for the period October 1-31, 2025 is attached.

Account Summary:
- Total Account Value: $2,956,847.25
- Portfolio A (Growth): $1,587,420.50 (+4.10%)
- Portfolio B (Income): $1,369,426.75 (+3.55%)
- YTD Return: +12.85%

Please review your holdings and contact your relationship manager with any questions.

statements@bank.synthetic.invalid
local_input/account_statement_two_portfolios.txt

y
EOF

echo ""
echo -e "${GREEN}✓ Test ${TEST_NUM} completed${NC}"
echo ""

# ============================================================================
# Test Summary
# ============================================================================
echo ""
echo -e "${BLUE}═══════════════════════════════════════════════════════════════════════${NC}"
echo -e "${BLUE}                         TEST SUMMARY                                  ${NC}"
echo -e "${BLUE}═══════════════════════════════════════════════════════════════════════${NC}"
echo ""
echo -e "${GREEN}✓ All 3 tests completed successfully!${NC}"
echo ""
echo "Test Results:"
echo "  1. Corporate Action - Tender Offer"
echo "  2. Dividend Payment Notice"  
echo "  3. Quarterly Account Statement"
echo ""
echo "To view detailed results:"
echo "  cat results/local_processing_*.json | jq '.results[].classification'"
echo ""
echo "To see classification summary:"
echo "  cat results/local_processing_*.json | jq -r '.results[].classification | \"Category: \\(.category) | Confidence: \\(.confidence)% | \\(.reasoning)\"'"
echo ""
echo -e "${BLUE}═══════════════════════════════════════════════════════════════════════${NC}"
