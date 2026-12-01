# -*- coding: utf-8 -*-
from odoo import fields, models


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    backpay_id = fields.Many2one(
        'hr.payroll.backpay',
        string='Back Payment',
        index=True,
        copy=False,
        ondelete='set null',
        check_company=True,
    )
