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
        string='Monthly Salary',
        compute='_compute_employee_info',
        store=True,
        readonly=True,
        currency_field='currency_id',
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

    # Input amounts
    overtime_amount = fields.Monetary(string='Overtime', currency_field='currency_id', default=0.0)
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

    payslip_id = fields.Many2one(
        'hr.payslip',
        string='Payslip',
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
            rec.version_id = employee._get_version(date)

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
            version = rec.version_id
            employee = rec.employee_id
            rec.department_id = version.department_id or employee.department_id
            rec.job_id = version.job_id or employee.job_id
            rec.monthly_salary = version._get_contract_wage() if version else 0.0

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
        'base_taxable_gross',
        'base_income_tax',
    )
    def _compute_amounts(self):
        for rec in self:
            taxable = float_round(
                (rec.overtime_amount or 0.0)
                + (rec.taxable_per_diem or 0.0)
                + (rec.taxable_allowance or 0.0)
                + (rec.retro_salary_diff or 0.0),
                precision_rounding=0.01,
            )
            base_gross = rec.base_taxable_gross or 0.0
            base_tax = rec.base_income_tax or 0.0
            combined = float_round(base_gross + taxable, precision_rounding=0.01)
            new_tax = ethiopian_employment_income_tax(combined) if taxable or base_gross else 0.0
            if base_tax or base_gross:
                if not base_tax and base_gross:
                    base_tax = ethiopian_employment_income_tax(base_gross)
                incr = float_round(max(0.0, new_tax - base_tax), precision_rounding=0.01)
            else:
                new_tax = ethiopian_employment_income_tax(taxable)
                incr = new_tax
            net = float_round(taxable + (rec.nontaxable_per_diem or 0.0) - incr, precision_rounding=0.01)

            rec.total_taxable_backpay = taxable
            rec.new_combined_gross = combined if (base_gross or taxable) else taxable
            rec.new_income_tax = new_tax
            rec.incremental_tax = incr
            rec.net_backpay = net

    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        if self.employee_id:
            if self.employee_id.company_id:
                self.company_id = self.employee_id.company_id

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
            base_gross = self._sum_payslip_line_amount(regular, GROSS_LINE_CODES)
            base_tax = self._sum_payslip_line_amount(regular, TAX_LINE_CODES)
            if float_is_zero(base_gross, precision_rounding=0.01):
                base_gross = self._sum_payslip_line_amount(regular, BASIC_LINE_CODES)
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
