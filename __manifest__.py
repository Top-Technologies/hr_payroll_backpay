# -*- coding: utf-8 -*-
{
    'name': 'HR Payroll Back Payments',
    'version': '19.0.1.1.2',
    'category': 'Human Resources/Payroll',
    'summary': 'Off-cycle back payments and retroactive salary adjustments with incremental income tax',
    'description': """
HR Payroll Back Payments
========================
Unified Payroll → Payslips → Back Payments workflow for:

* Prior-period unpaid earnings (overtime, taxable/non-taxable per diem, allowances)
* Retroactive salary arrears from wage increases effective in previous months
* Incremental (before/after) Ethiopian employment income tax on taxable back pay

Creates a dedicated Back Payment salary structure and off-cycle payslip run.
    """,
    'author': 'Top Technologies',
    'website': 'https://www.odoo.com',
    'license': 'LGPL-3',
    'depends': ['hr', 'hr_payroll', 'mail'],
    'data': [
        'security/hr_payroll_backpay_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/hr_payroll_structure_data.xml',
        'views/hr_payroll_backpay_views.xml',
        'views/hr_payroll_backpay_menus.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
