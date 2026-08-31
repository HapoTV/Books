"""Standard Chart of Accounts template (ZAR) applied to every entity, and the 7 Hapo entities."""

HAPO_ENTITIES = [
    {"name": "Hapo Electronics", "legal_name": "Hapo Electronics (Pty) Ltd", "entity_type": "subsidiary"},
    {"name": "Hapo Media", "legal_name": "Hapo Media (Pty) Ltd", "entity_type": "subsidiary"},
    {"name": "Hapo Payment Solutions", "legal_name": "Hapo Payment Solutions (Pty) Ltd", "entity_type": "subsidiary"},
    {"name": "Hapo Technology", "legal_name": "Hapo Technology (Pty) Ltd", "entity_type": "subsidiary"},
    {"name": "Hapo Cloud Solutions", "legal_name": "Hapo Cloud Solutions (Pty) Ltd", "entity_type": "subsidiary"},
    {"name": "Hapo Energy Solutions", "legal_name": "Hapo Energy Solutions (Pty) Ltd", "entity_type": "subsidiary"},
    {"name": "Hapo Group", "legal_name": "Hapo Group Holdings (Pty) Ltd", "entity_type": "holding"},
]

# Standard COA: (code, name, account_type, account_subtype)
STANDARD_COA = [
    # Assets
    ("1000", "Bank - Current Account", "asset", "bank"),
    ("1010", "Petty Cash", "asset", "cash"),
    ("1100", "Accounts Receivable", "asset", "current_asset"),
    ("1200", "Inventory", "asset", "current_asset"),
    ("1300", "Prepaid Expenses", "asset", "current_asset"),
    ("1400", "VAT Input (Receivable)", "asset", "current_asset"),
    ("1500", "Fixed Assets - Equipment", "asset", "fixed_asset"),
    ("1510", "Fixed Assets - Vehicles", "asset", "fixed_asset"),
    ("1590", "Accumulated Depreciation", "asset", "fixed_asset"),
    # Liabilities
    ("2000", "Accounts Payable", "liability", "current_liability"),
    ("2100", "VAT Output (Payable)", "liability", "current_liability"),
    ("2200", "Accrued Expenses", "liability", "current_liability"),
    ("2300", "Short-term Loans", "liability", "current_liability"),
    ("2500", "Long-term Loans", "liability", "non_current_liability"),
    ("2600", "Intercompany Loan", "liability", "current_liability"),
    # Equity
    ("3000", "Share Capital", "equity", "equity"),
    ("3100", "Retained Earnings", "equity", "equity"),
    ("3200", "Current Year Earnings", "equity", "equity"),
    ("3300", "Shareholder Contributions", "equity", "equity"),
    # Revenue
    ("4000", "Sales Revenue", "revenue", "operating_revenue"),
    ("4100", "Service Revenue", "revenue", "operating_revenue"),
    ("4200", "Other Income", "revenue", "other_revenue"),
    ("4300", "Interest Income", "revenue", "other_revenue"),
    # Expenses
    ("5000", "Cost of Goods Sold", "expense", "cost_of_sales"),
    ("6000", "Salaries & Wages", "expense", "operating_expense"),
    ("6100", "Rent Expense", "expense", "operating_expense"),
    ("6200", "Utilities", "expense", "operating_expense"),
    ("6300", "Bank Charges", "expense", "operating_expense"),
    ("6400", "Office Supplies", "expense", "operating_expense"),
    ("6500", "Marketing & Advertising", "expense", "operating_expense"),
    ("6600", "Professional Fees", "expense", "operating_expense"),
    ("6700", "Depreciation Expense", "expense", "operating_expense"),
    ("6800", "Travel & Entertainment", "expense", "operating_expense"),
    ("6900", "Interest Expense", "expense", "other_expense"),
]
