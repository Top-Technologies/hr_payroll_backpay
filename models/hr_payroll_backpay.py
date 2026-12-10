# -*- coding: utf-8 -*-
from calendar import monthrange
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero, float_round


TAX_LINE_CODES = ('TAX', 'DED_INCOME_TAX', 'INCOME_TAX', 'IED')
GROSS_LINE_CODES = ('GROSS', 'TAXABLE')
BASIC_LINE_CODES = ('BASIC',)


def ethiopian_employment_income_tax(taxable):
    """Monthly employment income tax (Proclamation No. 1395/2025 bands)."""
    taxable = taxable or 0.0
    if taxable <= 2000:
        tax = 0.0
    elif taxable <= 4000:
        tax = 0.15 * taxable - 300.0
    elif taxable <= 7000:
        tax = 0.20 * taxable - 500.0
    elif taxable <= 10000:
        tax = 0.25 * taxable - 850.0
    elif taxable <= 14000:
        tax = 0.30 * taxable - 1350.0
    else:
        tax = 0.35 * taxable - 2050.0
    return float_round(max(0.0, tax), precision_rounding=0.01)


def _iter_month_starts(date_from, date_to):
    if not date_from or not date_to or date_from > date_to:
        return
    cursor = date_from.replace(day=1)
    end = date_to.replace(day=1)
    while cursor <= end:
        yield cursor
        cursor += relativedelta(months=1)


def _month_bounds(month_start):
    last_day = monthrange(month_start.year, month_start.month)[1]
    return month_start, month_start.replace(day=last_day)


class HrPayrollBackpay(models.Model):
    _name = 'hr.payroll.backpay'
    _description = 'Payroll Back Payment'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'payment_date desc, id desc'
    _rec_name = 'employee_id'
    _check_company_auto = True

    name = fields.Char(
        string='Reference',
        required=True,
        copy=False,
        readonly=True,
        default='New',
        tracking=True,
    )
    employee_id = fields.Many2one(
        'hr.employee',
        string='Employee',
        required=True,
        tracking=True,
        ondelete='restrict',
        index=True,
    )
    version_id = fields.Many2one(
        'hr.version',
        string='Contract',
        compute='_compute_version_id',
        store=True,
        readonly=True,
    )
    department_id = fields.Many2one(
        'hr.department',
        string='Department',
        compute='_compute_employee_info',
        store=True,
        readonly=True,
    )
    job_id = fields.Many2one(
        'hr.job',
        string='Job Position',
        compute='_compute_employee_info',
        store=True,
        readonly=True,
    )
    monthly_salary = fields.Monetary(
        string='Wage (Basic Salary)',
        compute='_compute_employee_info',
        store=True,
        readonly=True,
        currency_field='currency_id',
    )
    daily_wage = fields.Monetary(
        string='Daily Wage',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
        currency_field='currency_id',
    )
    worked_days = fields.Float(
        string='Worked Days',
        default=30.0,
        digits=(16, 2),
        tracking=True,
    )
    new_worked_days = fields.Float(
        string='New Worked Days',
        default=30.0,
        digits=(16, 2),
        tracking=True,
    )
    worked_days_diff = fields.Float(
        string='Worked Days Difference',
        compute='_compute_worked_days_diff',
        store=True,
        digits=(16, 2),
    )
    worked_days_diff_amount = fields.Monetary(
        string='Worked Days Adjustment',
        compute='_compute_worked_days_diff',
        store=True,
        currency_field='currency_id',
    )
    tin_number = fields.Char(
        string='TIN Number',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
    )
    # Employee payroll profile fields (synced from hr.version / hr.employee Studio fields)
    utility_allowance = fields.Monetary(
        string='Utility Allowance',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
        currency_field='currency_id',
    )
    transport_allowance = fields.Monetary(
        string='Transport Allowance',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
        currency_field='currency_id',
    )
    per_diem = fields.Monetary(
        string='Per-Diem',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
        currency_field='currency_id',
    )
    per_diem_advance = fields.Monetary(
        string='Per-Diem Advance',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
        currency_field='currency_id',
    )
    provident_fund_8 = fields.Boolean(
        string='Provident Fund 8%',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
    )
    provident_fund_12 = fields.Boolean(
        string='Provident Fund 12%',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
    )
    pension_7 = fields.Boolean(
        string='Pension 7%',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
    )
    pension_11 = fields.Boolean(
        string='Pension 11%',
        compute='_compute_employee_payroll_profile',
        store=True,
        readonly=False,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
        tracking=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        related='company_id.currency_id',
        store=True,
        readonly=True,
    )
    reference_date_from = fields.Date(
        string='Reference Period From',
        required=True,
        tracking=True,
    )
    reference_date_to = fields.Date(
        string='Reference Period To',
        required=True,
        tracking=True,
    )
    payment_date = fields.Date(
        string='Payment Date',
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    reason = fields.Char(string='Reason', tracking=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('computed', 'Computed'),
            ('done', 'Done'),
            ('cancel', 'Cancelled'),
        ],
        string='Status',
        default='draft',
        required=True,
        copy=False,
        tracking=True,
        index=True,
    )

    # Overtime lines (multiple % bands & hours per employee)
    overtime_line_ids = fields.One2many(
        'hr.payroll.backpay.overtime',
        'backpay_id',
        string='Overtime Lines',
    )
    ot_125_hours = fields.Float(string='OT 150% Hours', compute='_compute_overtime_amount', store=True)
    ot_150_hours = fields.Float(string='OT 175% Hours', compute='_compute_overtime_amount', store=True)
    ot_200_hours = fields.Float(string='OT 200% Hours', compute='_compute_overtime_amount', store=True)
    ot_250_hours = fields.Float(string='OT 250% Hours', compute='_compute_overtime_amount', store=True)
    ot_125_amount = fields.Monetary(string='OT 150% (Birr)', compute='_compute_overtime_amount', store=True, currency_field='currency_id')
    ot_150_amount = fields.Monetary(string='OT 175% (Birr)', compute='_compute_overtime_amount', store=True, currency_field='currency_id')
    ot_200_amount = fields.Monetary(string='OT 200% (Birr)', compute='_compute_overtime_amount', store=True, currency_field='currency_id')
    ot_250_amount = fields.Monetary(string='OT 250% (Birr)', compute='_compute_overtime_amount', store=True, currency_field='currency_id')

    # Input amounts
    overtime_amount = fields.Monetary(
        string='Total Overtime (Birr)',
        compute='_compute_overtime_amount',
        store=True,
        readonly=False,
        currency_field='currency_id',
        default=0.0,
    )
    taxable_per_diem = fields.Monetary(string='Taxable Per Diem', currency_field='currency_id', default=0.0)
    nontaxable_per_diem = fields.Monetary(
        string='Non-Taxable Per Diem',
        currency_field='currency_id',
        default=0.0,
    )
    taxable_allowance = fields.Monetary(string='Taxable Allowance', currency_field='currency_id', default=0.0)
    retro_salary_diff = fields.Monetary(
        string='Retroactive Salary Diff',
        currency_field='currency_id',
        default=0.0,
    )
    gross_salary = fields.Monetary(
        string='Gross Salary',
        compute='_compute_gross_salary',
        store=True,
        currency_field='currency_id',
    )

    # Baseline snapshot
    base_taxable_gross = fields.Monetary(
        string='Baseline Taxable Gross',
        currency_field='currency_id',
        readonly=True,
        copy=False,
    )
    base_income_tax = fields.Monetary(
        string='Baseline Income Tax',
        currency_field='currency_id',
        readonly=True,
        copy=False,
    )

    # Computed tax / net
    backpayment_gross = fields.Monetary(
        string='Backpayment Gross',
        compute='_compute_amounts',
        store=True,
        currency_field='currency_id',
    )
    total_taxable_backpay = fields.Monetary(
        string='Taxable Back Pay',
        compute='_compute_amounts',
        store=True,
        currency_field='currency_id',
    )
    new_combined_gross = fields.Monetary(
        string='Combined Gross',
        compute='_compute_amounts',
        store=True,
        currency_field='currency_id',
    )
    new_income_tax = fields.Monetary(
        string='Combined Income Tax',
        compute='_compute_amounts',
        store=True,
        currency_field='currency_id',
    )
    incremental_tax = fields.Monetary(
        string='Incremental Tax',
        compute='_compute_amounts',
        store=True,
        currency_field='currency_id',
    )
    net_backpay = fields.Monetary(
        string='Net Back Pay',
        compute='_compute_amounts',
        store=True,
        currency_field='currency_id',
    )

    # First Payroll (Original Paid) for Comparison & Difference page
    orig_basic_salary = fields.Monetary(string='First Basic Salary', currency_field='currency_id', default=0.0)
    orig_daily_wage = fields.Monetary(
        string='First Daily Wage',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    orig_worked_days = fields.Float(string='First Worked Days', default=28.0, digits=(16, 2))
    orig_ot_125_amount = fields.Monetary(
        string='First OT 150%',
        currency_field='currency_id',
        default=0.0,
    )
    orig_ot_150_amount = fields.Monetary(
        string='First OT 175%',
        currency_field='currency_id',
        default=0.0,
    )
    orig_ot_200_amount = fields.Monetary(
        string='First OT 200%',
        currency_field='currency_id',
        default=0.0,
    )
    orig_ot_250_amount = fields.Monetary(
        string='First OT 250%',
        currency_field='currency_id',
        default=0.0,
    )
    orig_overtime_total = fields.Monetary(
        string='First Total Overtime',
        compute='_compute_orig_overtime_total',
        store=True,
        readonly=False,
        currency_field='currency_id',
        default=0.0,
    )
    orig_gross_salary = fields.Monetary(
        string='First Gross Salary',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    orig_payroll_tax = fields.Monetary(
        string='First Payroll Tax',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    orig_pension_7 = fields.Monetary(
        string='First Pension 7%',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    orig_pension_11 = fields.Monetary(
        string='First Pension 11%',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    orig_net_salary = fields.Monetary(
        string='First Net Salary Due',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )

    # New / Corrected Payroll Comparison
    comp_new_gross = fields.Monetary(
        string='Backpay Total Gross',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    comp_new_tax = fields.Monetary(
        string='Backpay Payroll Tax',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    comp_new_pension_7 = fields.Monetary(
        string='Backpay Pension 7%',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    comp_new_pension_11 = fields.Monetary(
        string='Backpay Pension 11%',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    comp_new_net = fields.Monetary(
        string='Backpay Net Salary Due',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )

    # Difference (Backpay - First Payroll)
    diff_daily_wage = fields.Monetary(
        string='Daily Wage Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_basic_salary = fields.Monetary(
        string='Basic Salary Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_ot_125 = fields.Monetary(
        string='OT 150% Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_ot_150 = fields.Monetary(
        string='OT 175% Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_ot_200 = fields.Monetary(
        string='OT 200% Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_ot_250 = fields.Monetary(
        string='OT 250% Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_overtime_total = fields.Monetary(
        string='Total Overtime Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_gross_salary = fields.Monetary(
        string='Gross Salary Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_payroll_tax = fields.Monetary(
        string='Payroll Tax Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_pension_7 = fields.Monetary(
        string='Pension 7% Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_pension_11 = fields.Monetary(
        string='Pension 11% Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )
    diff_net_salary = fields.Monetary(
        string='Net Salary Difference',
        compute='_compute_comparison_totals',
        store=True,
        currency_field='currency_id',
    )

    payslip_id = fields.Many2one(
        'hr.payslip',
        string='Payslip',
        copy=False,
        readonly=True,
        check_company=True,
    )
    source_payslip_id = fields.Many2one(
        'hr.payslip',
        string='Fetched Paid Payslip',
        copy=False,
        readonly=True,
        check_company=True,
    )
    payslip_run_id = fields.Many2one(
        'hr.payslip.run',
        string='Payslip Batch',
        copy=False,
        readonly=True,
        check_company=True,
    )
    payslip_count = fields.Integer(compute='_compute_payslip_count')

    @api.depends('employee_id', 'employee_id.current_version_id', 'payment_date')
    def _compute_version_id(self):
        for rec in self:
            employee = rec.employee_id
            if not employee:
                rec.version_id = False
                continue
            date = rec.payment_date or fields.Date.context_today(rec)
            rec.version_id = employee._get_version(date) or employee.current_version_id

    @api.model
    def _read_studio_field(self, version, employee, candidates, default=0.0):
        """Read a Studio field from hr.version or hr.employee without failing if absent."""
        for record in (version, employee):
            if not record:
                continue
            for fname in candidates:
                if fname in record._fields:
                    val = record[fname]
                    if val not in (False, None, ''):
                        return val
        return default

    @api.model
    def _read_employee_tin(self, version, employee):
        """Read TIN number from hr.employee or hr.version (including Studio/custom TIN fields)."""
        candidates = (
            'x_studio_tin_number',
            'x_studio_tin_no',
            'x_studio_tin',
            'tin_number',
            'tin_no',
            'tin',
            'x_tin',
            'x_tin_number',
            'l10n_et_tin',
            'vat',
            'identification_id',
        )
        # Prefer employee first for TIN, then version
        val = self._read_studio_field(employee, version, candidates, '')
        if val:
            return str(val)
        # Fallback: scan any custom/Studio field containing 'tin' on employee or version
        for record in (employee, version):
            if not record:
                continue
            for fname, field in record._fields.items():
                if 'tin' in fname.lower() and field.type in ('char', 'integer'):
                    fval = record[fname]
                    if fval not in (False, None, ''):
                        return str(fval)
        if employee and getattr(employee, 'work_contact_id', False) and employee.work_contact_id.vat:
            return str(employee.work_contact_id.vat)
        return ''

    @api.depends(
        'employee_id',
        'version_id',
        'version_id.department_id',
        'version_id.job_id',
        'version_id.wage',
        'employee_id.department_id',
        'employee_id.job_id',
    )
    def _compute_employee_info(self):
        for rec in self:
            version = rec.version_id or rec.employee_id.current_version_id
            employee = rec.employee_id
            rec.department_id = (version.department_id if version else False) or employee.department_id
            rec.job_id = (version.job_id if version else False) or employee.job_id
            rec.monthly_salary = version._get_contract_wage() if version else 0.0

    @api.depends(
        'employee_id',
        'version_id',
        'version_id.wage',
    )
    def _compute_employee_payroll_profile(self):
        for rec in self:
            version = rec.version_id or rec.employee_id.current_version_id
            employee = rec.employee_id
            wage = version._get_contract_wage() if version else 0.0
            daily = self._read_studio_field(
                version, employee, ('x_studio_daily_wage', 'daily_wage'), None
            )
            rec.daily_wage = (
                float_round(daily, precision_rounding=0.01)
                if daily is not None
                else float_round(wage / 30.0, precision_rounding=0.01)
            )
            rec.tin_number = self._read_employee_tin(version, employee)
            rec.utility_allowance = self._read_studio_field(
                version, employee, ('x_studio_utility_allowance',), 0.0
            )
            rec.transport_allowance = self._read_studio_field(
                version, employee, ('x_studio_transport_allowance',), 0.0
            )
            rec.per_diem = self._read_studio_field(
                version, employee, ('x_studio_per_diem', 'x_studio_perdiem'), 0.0
            )
            rec.per_diem_advance = self._read_studio_field(
                version, employee, ('x_studio_per_diem_advance', 'x_studio_perdiem_advance'), 0.0
            )
            rec.provident_fund_8 = bool(self._read_studio_field(
                version, employee, ('x_studio_provident_fund_8', 'x_studio_provident_fund_8_'), False
            ))
            rec.provident_fund_12 = bool(self._read_studio_field(
                version, employee, ('x_studio_provident_fund_12', 'x_studio_provident_fund_12_'), False
            ))
            rec.pension_7 = bool(self._read_studio_field(
                version, employee, ('x_studio_pension_7', 'x_studio_pension_7_'), False
            ))
            rec.pension_11 = bool(self._read_studio_field(
                version, employee, ('x_studio_pension_11', 'x_studio_pension_11_'), False
            ))

    @api.depends('worked_days', 'new_worked_days', 'daily_wage')
    def _compute_worked_days_diff(self):
        for rec in self:
            diff = float_round((rec.new_worked_days or 0.0) - (rec.worked_days or 0.0), precision_rounding=0.01)
            rec.worked_days_diff = diff
            rec.worked_days_diff_amount = float_round(
                diff * (rec.daily_wage or 0.0),
                precision_rounding=0.01,
            )

    @api.depends(
        'overtime_line_ids.amount',
        'overtime_line_ids.overtime_rate',
        'overtime_line_ids.overtime_hours',
    )
    def _compute_overtime_amount(self):
        for rec in self:
            h125 = h150 = h200 = h250 = 0.0
            a125 = a150 = a200 = a250 = 0.0
            for line in rec.overtime_line_ids:
                rate = line.overtime_rate
                hrs = line.overtime_hours or 0.0
                amt = line.amount or 0.0
                if rate in ('1.50', '150', '1.25', '125'):
                    h125 += hrs
                    a125 += amt
                elif rate in ('1.75', '175'):
                    h150 += hrs
                    a150 += amt
                elif rate in ('2.00', '200'):
                    h200 += hrs
                    a200 += amt
                elif rate in ('2.50', '250'):
                    h250 += hrs
                    a250 += amt
            rec.ot_125_hours = float_round(h125, precision_rounding=0.01)
            rec.ot_150_hours = float_round(h150, precision_rounding=0.01)
            rec.ot_200_hours = float_round(h200, precision_rounding=0.01)
            rec.ot_250_hours = float_round(h250, precision_rounding=0.01)
            rec.ot_125_amount = float_round(a125, precision_rounding=0.01)
            rec.ot_150_amount = float_round(a150, precision_rounding=0.01)
            rec.ot_200_amount = float_round(a200, precision_rounding=0.01)
            rec.ot_250_amount = float_round(a250, precision_rounding=0.01)
            if rec.overtime_line_ids:
                rec.overtime_amount = float_round(
                    sum(rec.overtime_line_ids.mapped('amount')),
                    precision_rounding=0.01,
                )
            elif not rec.overtime_amount:
                rec.overtime_amount = 0.0

    @api.depends(
        'monthly_salary',
        'overtime_amount',
        'utility_allowance',
        'transport_allowance',
        'per_diem',
        'taxable_per_diem',
        'nontaxable_per_diem',
        'taxable_allowance',
        'retro_salary_diff',
        'worked_days_diff_amount',
    )
    def _compute_gross_salary(self):
        for rec in self:
            rec.gross_salary = float_round(
                (rec.monthly_salary or 0.0)
                + (rec.overtime_amount or 0.0)
                + (rec.utility_allowance or 0.0)
                + (rec.transport_allowance or 0.0)
                + (rec.per_diem or 0.0)
                + (rec.taxable_per_diem or 0.0)
                + (rec.nontaxable_per_diem or 0.0)
                + (rec.taxable_allowance or 0.0)
                + (rec.retro_salary_diff or 0.0)
                + (rec.worked_days_diff_amount or 0.0),
                precision_rounding=0.01,
            )

    @api.depends('payslip_id')
    def _compute_payslip_count(self):
        for rec in self:
            rec.payslip_count = 1 if rec.payslip_id else 0

    @api.depends(
        'overtime_amount',
        'taxable_per_diem',
        'nontaxable_per_diem',
        'taxable_allowance',
        'retro_salary_diff',
        'worked_days_diff_amount',
        'orig_gross_salary',
        'orig_payroll_tax',
        'diff_pension_7',
        'base_taxable_gross',
        'base_income_tax',
    )
    def _compute_amounts(self):
        for rec in self:
            inputs_gross = float_round(
                (rec.overtime_amount or 0.0)
                + (rec.taxable_per_diem or 0.0)
                + (rec.nontaxable_per_diem or 0.0)
                + (rec.taxable_allowance or 0.0)
                + (rec.retro_salary_diff or 0.0),
                precision_rounding=0.01,
            )
            taxable = float_round(
                (rec.overtime_amount or 0.0)
                + (rec.taxable_per_diem or 0.0)
                + (rec.taxable_allowance or 0.0)
                + (rec.retro_salary_diff or 0.0)
                + (rec.worked_days_diff_amount or 0.0),
                precision_rounding=0.01,
            )
            base_gross = rec.base_taxable_gross or rec.orig_gross_salary or 0.0
            base_tax = rec.base_income_tax or rec.orig_payroll_tax or 0.0
            combined = float_round(base_gross + taxable, precision_rounding=0.01)
            new_tax = ethiopian_employment_income_tax(combined) if taxable or base_gross else 0.0
            if base_tax or base_gross:
                if not base_tax and base_gross:
                    base_tax = ethiopian_employment_income_tax(base_gross)
                incr = float_round(max(0.0, new_tax - base_tax), precision_rounding=0.01)
            else:
                new_tax = ethiopian_employment_income_tax(taxable)
                incr = new_tax
            net = float_round(
                taxable + (rec.nontaxable_per_diem or 0.0) - incr - (rec.diff_pension_7 or 0.0),
                precision_rounding=0.01,
            )

            rec.backpayment_gross = inputs_gross
            rec.total_taxable_backpay = taxable
            rec.new_combined_gross = combined if (base_gross or taxable) else taxable
            rec.new_income_tax = new_tax
            rec.incremental_tax = incr
            rec.net_backpay = net

    @api.depends(
        'orig_ot_125_amount',
        'orig_ot_150_amount',
        'orig_ot_200_amount',
        'orig_ot_250_amount',
    )
    def _compute_orig_overtime_total(self):
        for rec in self:
            band_sum = (
                (rec.orig_ot_125_amount or 0.0)
                + (rec.orig_ot_150_amount or 0.0)
                + (rec.orig_ot_200_amount or 0.0)
                + (rec.orig_ot_250_amount or 0.0)
            )
            if band_sum:
                rec.orig_overtime_total = float_round(band_sum, precision_rounding=0.01)
            elif not rec.orig_overtime_total:
                rec.orig_overtime_total = 0.0

    @api.depends(
        'monthly_salary',
        'daily_wage',
        'new_worked_days',
        'ot_125_amount',
        'ot_150_amount',
        'ot_200_amount',
        'ot_250_amount',
        'overtime_amount',
        'utility_allowance',
        'transport_allowance',
        'per_diem',
        'taxable_per_diem',
        'nontaxable_per_diem',
        'taxable_allowance',
        'pension_7',
        'pension_11',
        'orig_basic_salary',
        'orig_worked_days',
        'orig_ot_125_amount',
        'orig_ot_150_amount',
        'orig_ot_200_amount',
        'orig_ot_250_amount',
        'orig_overtime_total',
    )
    def _compute_comparison_totals(self):
        for rec in self:
            new_basic = rec.monthly_salary or 0.0
            new_days = rec.new_worked_days or 0.0
            new_prorated = (new_basic / 30.0) * new_days if new_days else 0.0
            new_allowances = (
                (rec.utility_allowance or 0.0)
                + (rec.transport_allowance or 0.0)
                + (rec.per_diem or 0.0)
                + (rec.taxable_per_diem or 0.0)
                + (rec.nontaxable_per_diem or 0.0)
                + (rec.taxable_allowance or 0.0)
            )
            new_gross = float_round(
                new_prorated + (rec.overtime_amount or 0.0) + new_allowances,
                precision_rounding=0.01,
            )
            new_tax = ethiopian_employment_income_tax(new_gross) if new_gross else 0.0
            new_p7 = float_round(new_basic * 0.07, precision_rounding=0.01) if rec.pension_7 else 0.0
            new_p11 = float_round(new_basic * 0.11, precision_rounding=0.01) if rec.pension_11 else 0.0
            new_net = float_round(new_gross - new_tax - new_p7, precision_rounding=0.01)

            orig_basic = rec.orig_basic_salary or 0.0
            orig_daily = float_round(orig_basic / 30.0, precision_rounding=0.01)
            orig_days = rec.orig_worked_days or 0.0
            orig_prorated = (orig_basic / 30.0) * orig_days if orig_days else 0.0
            o125 = rec.orig_ot_125_amount or 0.0
            o150 = rec.orig_ot_150_amount or 0.0
            o200 = rec.orig_ot_200_amount or 0.0
            o250 = rec.orig_ot_250_amount or 0.0
            orig_ot_total = rec.orig_overtime_total or float_round(o125 + o150 + o200 + o250, precision_rounding=0.01)
            orig_gross = float_round(orig_prorated + orig_ot_total, precision_rounding=0.01)
            orig_tax = ethiopian_employment_income_tax(orig_gross) if orig_gross else 0.0
            orig_p7 = float_round(orig_basic * 0.07, precision_rounding=0.01) if rec.pension_7 else 0.0
            orig_p11 = float_round(orig_basic * 0.11, precision_rounding=0.01) if rec.pension_11 else 0.0
            orig_net = float_round(orig_gross - orig_tax - orig_p7, precision_rounding=0.01)

            rec.orig_daily_wage = orig_daily
            rec.orig_gross_salary = orig_gross
            rec.orig_payroll_tax = orig_tax
            rec.orig_pension_7 = orig_p7
            rec.orig_pension_11 = orig_p11
            rec.orig_net_salary = orig_net

            rec.comp_new_gross = new_gross
            rec.comp_new_tax = new_tax
            rec.comp_new_pension_7 = new_p7
            rec.comp_new_pension_11 = new_p11
            rec.comp_new_net = new_net

            rec.diff_daily_wage = float_round((rec.daily_wage or 0.0) - orig_daily, precision_rounding=0.01)
            rec.diff_basic_salary = float_round(new_basic - orig_basic, precision_rounding=0.01)
            rec.diff_ot_125 = float_round((rec.ot_125_amount or 0.0) - o125, precision_rounding=0.01)
            rec.diff_ot_150 = float_round((rec.ot_150_amount or 0.0) - o150, precision_rounding=0.01)
            rec.diff_ot_200 = float_round((rec.ot_200_amount or 0.0) - o200, precision_rounding=0.01)
            rec.diff_ot_250 = float_round((rec.ot_250_amount or 0.0) - o250, precision_rounding=0.01)
            rec.diff_overtime_total = float_round((rec.overtime_amount or 0.0) - orig_ot_total, precision_rounding=0.01)
            rec.diff_gross_salary = float_round(new_gross - orig_gross, precision_rounding=0.01)
            rec.diff_payroll_tax = float_round(new_tax - orig_tax, precision_rounding=0.01)
            rec.diff_pension_7 = float_round(new_p7 - orig_p7, precision_rounding=0.01)
            rec.diff_pension_11 = float_round(new_p11 - orig_p11, precision_rounding=0.01)
            rec.diff_net_salary = float_round(new_net - orig_net, precision_rounding=0.01)

    @api.onchange('employee_id', 'reference_date_to')
    def _onchange_employee_id(self):
        if self.employee_id:
            if self.employee_id.company_id:
                self.company_id = self.employee_id.company_id
            self._populate_from_last_payslip()

    def _get_last_regular_payslip(self):
        self.ensure_one()
        if not self.employee_id:
            return self.env['hr.payslip']
        domain = [
            ('employee_id', '=', self.employee_id.id),
            ('state', 'in', ('validated', 'paid')),
            ('backpay_id', '=', False),
            ('struct_id.code', '!=', 'BACKPAY'),
        ]
        if self.company_id:
            domain.append(('company_id', '=', self.company_id.id))
        if self.reference_date_to:
            slip = self.env['hr.payslip'].search(
                domain + [('date_to', '<=', self.reference_date_to)],
                order='date_to desc, id desc',
                limit=1,
            )
            if slip:
                return slip
        return self.env['hr.payslip'].search(domain, order='date_to desc, id desc', limit=1)

    def _populate_from_last_payslip(self, slip=None):
        for rec in self:
            target_slip = slip or rec._get_last_regular_payslip()
            if not target_slip:
                continue
            rec.source_payslip_id = target_slip.id
            paid_basic = rec._sum_payslip_line_amount(target_slip, BASIC_LINE_CODES)
            if float_is_zero(paid_basic, precision_rounding=0.01) and target_slip.version_id:
                paid_basic = target_slip.version_id._get_contract_wage()
            rec.orig_basic_salary = float_round(paid_basic, precision_rounding=0.01)

            worked_lines = target_slip.worked_days_line_ids.filtered(
                lambda w: not w.work_entry_type_id or w.work_entry_type_id.code != 'OUT'
            )
            days = sum(worked_lines.mapped('number_of_days')) if worked_lines else 0.0
            if not float_is_zero(days, precision_rounding=0.01):
                days = float_round(days, precision_rounding=0.01)
                rec.worked_days = days
                rec.orig_worked_days = days

            # Fetch actual overtime paid on the first regular payslip (0.0 if none was paid)
            ot125 = rec._sum_payslip_line_amount(target_slip, ('OT150', 'OVERTIME_150', 'OT125', 'OVERTIME_125'))
            ot150 = rec._sum_payslip_line_amount(target_slip, ('OT175', 'OVERTIME_175'))
            ot200 = rec._sum_payslip_line_amount(target_slip, ('OT200', 'OVERTIME_200'))
            ot250 = rec._sum_payslip_line_amount(target_slip, ('OT250', 'OVERTIME_250'))
            ot_gen = rec._sum_payslip_line_amount(target_slip, ('OVERTIME', 'OT'))
            rec.orig_ot_125_amount = ot125
            rec.orig_ot_150_amount = ot150
            rec.orig_ot_200_amount = ot200
            rec.orig_ot_250_amount = ot250
            rec.orig_overtime_total = float_round(
                ot125 + ot150 + ot200 + ot250 + ot_gen,
                precision_rounding=0.01,
            )

            p7_paid = rec._sum_payslip_line_amount(target_slip, ('PENSION_7',))
            p11_paid = rec._sum_payslip_line_amount(target_slip, ('PENSION_11',))
            if not float_is_zero(p7_paid, precision_rounding=0.01):
                rec.pension_7 = True
            if not float_is_zero(p11_paid, precision_rounding=0.01):
                rec.pension_11 = True

            base_gross = rec._sum_payslip_line_amount(target_slip, ('GROSS',))
            if float_is_zero(base_gross, precision_rounding=0.01):
                base_gross = rec._sum_payslip_line_amount(target_slip, ('TAXABLE',))
            if float_is_zero(base_gross, precision_rounding=0.01):
                base_gross = paid_basic
            base_tax = rec._sum_payslip_line_amount(target_slip, TAX_LINE_CODES)
            if float_is_zero(base_tax, precision_rounding=0.01) and base_gross:
                base_tax = ethiopian_employment_income_tax(base_gross)
            rec.base_taxable_gross = float_round(base_gross, precision_rounding=0.01)
            rec.base_income_tax = float_round(base_tax, precision_rounding=0.01)

    def action_fetch_paid_payroll(self):
        """Strictly fetch and display the paid/validated regular payslip for the selected period."""
        self._ensure_draft_or_computed()
        for rec in self:
            if not rec.employee_id:
                raise UserError(_('Select an employee first.'))
            if not rec.reference_date_from or not rec.reference_date_to:
                raise UserError(_('Set Reference Period From and Reference Period To before fetching paid payroll.'))
            slips = rec._get_regular_period_payslips().sorted(
                key=lambda s: (s.date_to or s.date_from, s.id),
                reverse=True,
            )
            if not slips:
                raise UserError(_(
                    'No validated or paid regular payslip found for %(employee)s between %(date_from)s and %(date_to)s.',
                    employee=rec.employee_id.name,
                    date_from=rec.reference_date_from,
                    date_to=rec.reference_date_to,
                ))
            rec._populate_from_last_payslip(slip=slips[0])
            rec._compute_comparison_totals()
            rec._compute_amounts()
        return True

    @api.constrains('reference_date_from', 'reference_date_to')
    def _check_reference_dates(self):
        for rec in self:
            if rec.reference_date_from and rec.reference_date_to:
                if rec.reference_date_from > rec.reference_date_to:
                    raise ValidationError(_(
                        'Reference Period From must be on or before Reference Period To.'
                    ))

    @api.constrains(
        'overtime_amount',
        'taxable_per_diem',
        'nontaxable_per_diem',
        'taxable_allowance',
        'retro_salary_diff',
    )
    def _check_non_negative_amounts(self):
        for rec in self:
            for field_name in (
                'overtime_amount',
                'taxable_per_diem',
                'nontaxable_per_diem',
                'taxable_allowance',
                'retro_salary_diff',
            ):
                if float_compare(rec[field_name] or 0.0, 0.0, precision_rounding=0.01) < 0:
                    raise ValidationError(_(
                        'Amounts cannot be negative (%(field)s).',
                        field=field_name,
                    ))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('hr.payroll.backpay') or 'New'
            if vals.get('employee_id') and not vals.get('company_id'):
                employee = self.env['hr.employee'].browse(vals['employee_id'])
                if employee.company_id:
                    vals['company_id'] = employee.company_id.id
        return super().create(vals_list)

    def action_draft(self):
        for rec in self:
            if rec.state == 'done' and rec.payslip_id and rec.payslip_id.state in ('validated', 'paid'):
                raise UserError(_(
                    'Cannot reset %(name)s: cancel the confirmed payslip first.',
                    name=rec.display_name,
                ))
        self.write({'state': 'draft'})

    def action_cancel(self):
        for rec in self:
            if rec.state == 'done' and rec.payslip_id and rec.payslip_id.state in ('validated', 'paid'):
                raise UserError(_(
                    'Cannot cancel %(name)s: cancel the confirmed payslip first.',
                    name=rec.display_name,
                ))
        self.write({'state': 'cancel'})

    def _ensure_draft_or_computed(self):
        if any(rec.state not in ('draft', 'computed') for rec in self):
            raise UserError(_('This action is only available on draft or computed back payments.'))

    def _get_backpay_structure(self):
        structure = self.env.ref(
            'hr_payroll_backpay.structure_backpay',
            raise_if_not_found=False,
        )
        if not structure:
            structure = self.env['hr.payroll.structure'].search([('code', '=', 'BACKPAY')], limit=1)
        if not structure:
            raise UserError(_(
                'Back Payment Structure not found. Please upgrade the hr_payroll_backpay module.'
            ))
        return structure

    @api.model
    def _sum_payslip_line_amount(self, payslips, codes):
        total = 0.0
        code_set = set(codes)
        for slip in payslips:
            matched = slip.line_ids.filtered(lambda l: l.code in code_set)
            total += sum(matched.mapped('total'))
        return float_round(abs(total), precision_rounding=0.01)

    def _get_regular_period_payslips(self):
        self.ensure_one()
        return self.env['hr.payslip'].search([
            ('employee_id', '=', self.employee_id.id),
            ('company_id', '=', self.company_id.id),
            ('state', 'in', ('validated', 'paid')),
            ('date_from', '<=', self.reference_date_to),
            ('date_to', '>=', self.reference_date_from),
            ('backpay_id', '=', False),
            ('struct_id.code', '!=', 'BACKPAY'),
        ])

    def _get_prior_backpay_records(self):
        self.ensure_one()
        return self.search([
            ('employee_id', '=', self.employee_id.id),
            ('company_id', '=', self.company_id.id),
            ('state', '=', 'done'),
            ('id', '!=', self.id),
            ('reference_date_from', '<=', self.reference_date_to),
            ('reference_date_to', '>=', self.reference_date_from),
        ])

    def _fetch_baseline_from_payslips(self):
        self.ensure_one()
        regular = self._get_regular_period_payslips()

        if regular:
            base_gross = self._sum_payslip_line_amount(regular, ('GROSS',))
            if float_is_zero(base_gross, precision_rounding=0.01):
                base_gross = self._sum_payslip_line_amount(regular, ('TAXABLE',))
            if float_is_zero(base_gross, precision_rounding=0.01):
                base_gross = self._sum_payslip_line_amount(regular, BASIC_LINE_CODES)
            base_tax = self._sum_payslip_line_amount(regular, TAX_LINE_CODES)
            if float_is_zero(base_tax, precision_rounding=0.01) and base_gross:
                base_tax = ethiopian_employment_income_tax(base_gross)
        else:
            version = self.employee_id._get_version(self.reference_date_to)
            wage = version._get_contract_wage() if version else 0.0
            base_gross = float_round(wage, precision_rounding=0.01)
            base_tax = ethiopian_employment_income_tax(base_gross)

        prior = self._get_prior_backpay_records()
        if prior:
            base_gross = float_round(
                base_gross + sum(prior.mapped('total_taxable_backpay')),
                precision_rounding=0.01,
            )
            base_tax = float_round(
                base_tax + sum(prior.mapped('incremental_tax')),
                precision_rounding=0.01,
            )
        return base_gross, base_tax

    def action_fetch_retroactive_adjustments(self):
        """Fill retro_salary_diff from current wage vs paid BASIC in the reference period."""
        self._ensure_draft_or_computed()
        for rec in self:
            if not rec.employee_id:
                raise UserError(_('Select an employee first.'))
            if not rec.reference_date_from or not rec.reference_date_to:
                raise UserError(_('Set the reference period before fetching retroactive adjustments.'))

            total_diff = 0.0
            notes = []
            for month_start in _iter_month_starts(rec.reference_date_from, rec.reference_date_to):
                period_from, period_to = _month_bounds(month_start)
                period_from = max(period_from, rec.reference_date_from)
                period_to = min(period_to, rec.reference_date_to)

                month_slips = self.env['hr.payslip'].search([
                    ('employee_id', '=', rec.employee_id.id),
                    ('company_id', '=', rec.company_id.id),
                    ('state', 'in', ('validated', 'paid')),
                    ('date_from', '<=', period_to),
                    ('date_to', '>=', period_from),
                    ('backpay_id', '=', False),
                    ('struct_id.code', '!=', 'BACKPAY'),
                ])
                if not month_slips:
                    continue

                paid_basic = self._sum_payslip_line_amount(month_slips, BASIC_LINE_CODES)
                version = rec.employee_id._get_version(period_to)
                current_wage = version._get_contract_wage() if version else 0.0
                diff = float_round(max(0.0, current_wage - paid_basic), precision_rounding=0.01)
                if float_is_zero(diff, precision_rounding=0.01):
                    continue
                total_diff += diff
                notes.append(_(
                    '%(period)s: %(wage).2f − %(paid).2f = %(diff).2f',
                    period='%s → %s' % (period_from, period_to),
                    wage=current_wage,
                    paid=paid_basic,
                    diff=diff,
                ))

            if float_is_zero(total_diff, precision_rounding=0.01):
                raise UserError(_(
                    'No positive salary difference found for %(employee)s in the reference period.',
                    employee=rec.employee_id.name,
                ))

            rec.write({
                'retro_salary_diff': float_round(total_diff, precision_rounding=0.01),
                'reason': rec.reason or '; '.join(notes),
                'state': 'draft',
            })
            rec._populate_from_last_payslip()
        return True

    def action_compute_incremental_taxes(self):
        self._ensure_draft_or_computed()
        for rec in self:
            if not rec.employee_id:
                raise UserError(_('Select an employee first.'))
            total_input = (
                rec.overtime_amount + rec.taxable_per_diem + rec.nontaxable_per_diem
                + rec.taxable_allowance + rec.retro_salary_diff
            )
            if float_is_zero(total_input, precision_rounding=0.01):
                raise UserError(_(
                    'Enter at least one back-pay amount for %(employee)s.',
                    employee=rec.employee_id.name,
                ))
            base_gross, base_tax = rec._fetch_baseline_from_payslips()
            rec.write({
                'base_taxable_gross': base_gross,
                'base_income_tax': base_tax,
            })
            if float_compare(rec.net_backpay, 0.0, precision_rounding=0.01) < 0:
                raise UserError(_(
                    'Incremental tax exceeds gross back pay for %(employee)s.',
                    employee=rec.employee_id.name,
                ))
            rec.state = 'computed'
        return True

    def action_generate_payslips(self):
        self.ensure_one()
        if self.state != 'computed':
            raise UserError(_('Compute incremental taxes before generating the payslip.'))
        if self.payslip_id and self.payslip_id.state != 'cancel':
            raise UserError(_(
                'A payslip already exists for %(employee)s. Cancel it before regenerating.',
                employee=self.employee_id.name,
            ))

        self.action_compute_incremental_taxes()

        structure = self._get_backpay_structure()
        input_types = {
            code: self.env.ref(xmlid)
            for code, xmlid in (
                ('OVERTIME', 'hr_payroll_backpay.input_type_overtime'),
                ('PER_DIEM_TAX', 'hr_payroll_backpay.input_type_per_diem_tax'),
                ('PER_DIEM_NONTAX', 'hr_payroll_backpay.input_type_per_diem_nontax'),
                ('ALLOWANCE', 'hr_payroll_backpay.input_type_allowance'),
                ('RETRO_SALARY', 'hr_payroll_backpay.input_type_retro_salary'),
                ('INCREMENTAL_TAX', 'hr_payroll_backpay.input_type_incremental_tax'),
            )
        }

        pay_from = self.payment_date.replace(day=1)
        pay_to = self.payment_date.replace(
            day=monthrange(self.payment_date.year, self.payment_date.month)[1]
        )
        version = self.version_id or self.employee_id._get_version(self.payment_date)
        if not version:
            raise UserError(_(
                'Employee %(employee)s has no contract version on %(date)s.',
                employee=self.employee_id.name,
                date=self.payment_date,
            ))

        run = self.payslip_run_id
        if not run:
            run = self.env['hr.payslip.run'].create({
                'name': _('Back Payment %s', self.name),
                'date_start': pay_from,
                'date_end': pay_to,
                'company_id': self.company_id.id,
                'structure_id': structure.id,
            })

        input_commands = []
        mapping = [
            ('OVERTIME', self.overtime_amount),
            ('PER_DIEM_TAX', self.taxable_per_diem),
            ('PER_DIEM_NONTAX', self.nontaxable_per_diem),
            ('ALLOWANCE', self.taxable_allowance),
            ('RETRO_SALARY', self.retro_salary_diff),
            ('INCREMENTAL_TAX', self.incremental_tax),
        ]
        for code, amount in mapping:
            if float_compare(amount, 0.0, precision_rounding=0.01) > 0:
                input_commands.append((0, 0, {
                    'input_type_id': input_types[code].id,
                    'amount': amount,
                    'name': input_types[code].name,
                }))

        slip = self.env['hr.payslip'].create({
            'employee_id': self.employee_id.id,
            'version_id': version.id,
            'struct_id': structure.id,
            'date_from': pay_from,
            'date_to': pay_to,
            'payslip_run_id': run.id,
            'company_id': self.company_id.id,
            'backpay_id': self.id,
            'input_line_ids': input_commands,
            'name': _('Back Payment %s — %s', self.name, self.employee_id.name),
        })
        slip.with_context(no_paid_amount=True).compute_sheet()
        slip.action_payslip_done()

        self.write({
            'payslip_id': slip.id,
            'payslip_run_id': run.id,
            'state': 'done',
        })
        return self.action_open_payslips()

    def action_open_payslips(self):
        self.ensure_one()
        if self.payslip_id:
            return {
                'type': 'ir.actions.act_window',
                'name': _('Back Payment Payslip'),
                'res_model': 'hr.payslip',
                'view_mode': 'form',
                'res_id': self.payslip_id.id,
            }
        return {
            'type': 'ir.actions.act_window',
            'name': _('Back Payment Payslips'),
            'res_model': 'hr.payslip',
            'view_mode': 'list,form',
            'domain': [('backpay_id', '=', self.id)],
        }


class HrPayrollBackpayOvertime(models.Model):
    _name = 'hr.payroll.backpay.overtime'
    _description = 'Back Payment Overtime Line'
    _order = 'id asc'

    backpay_id = fields.Many2one(
        'hr.payroll.backpay',
        string='Back Payment',
        required=True,
        ondelete='cascade',
        index=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='backpay_id.currency_id',
        store=True,
        readonly=True,
    )
    daily_wage = fields.Monetary(
        string='Daily Wage',
        related='backpay_id.daily_wage',
        store=True,
        readonly=True,
        currency_field='currency_id',
    )
    overtime_rate = fields.Selection(
        selection=[
            ('1.50', '150%'),
            ('1.75', '175%'),
            ('2.00', '200%'),
            ('2.50', '250%'),
        ],
        string='Overtime Rate (%)',
        required=True,
        default='1.50',
    )
    overtime_hours = fields.Float(
        string='Overtime Hours',
        required=True,
        default=0.0,
        digits=(16, 2),
    )
    amount = fields.Monetary(
        string='Overtime (Birr)',
        compute='_compute_amount',
        store=True,
        currency_field='currency_id',
    )

    @api.depends('overtime_hours', 'overtime_rate', 'daily_wage', 'backpay_id.daily_wage')
    def _compute_amount(self):
        for line in self:
            hours = line.overtime_hours or 0.0
            raw_rate = float(line.overtime_rate) if line.overtime_rate else 0.0
            multiplier = raw_rate / 100.0 if raw_rate > 10.0 else raw_rate
            daily = line.backpay_id.daily_wage or line.daily_wage or 0.0
            hourly_wage = daily / 8.0
            line.amount = float_round(hourly_wage * hours * multiplier, precision_rounding=0.01)

    @api.constrains('overtime_hours')
    def _check_overtime_hours(self):
        for line in self:
            if float_compare(line.overtime_hours or 0.0, 0.0, precision_rounding=0.01) < 0:
                raise ValidationError(_('Overtime Hours cannot be negative.'))
