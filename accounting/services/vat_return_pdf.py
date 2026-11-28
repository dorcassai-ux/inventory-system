"""GRA-style VAT return PDF (ReportLab). Figures come from stored VATReturn only."""
from decimal import Decimal
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _money(x) -> str:
    v = x if isinstance(x, Decimal) else Decimal(str(x or 0))
    return f'GH₵ {v:,.2f}'


def build_vat_return_pdf(vat_return) -> bytes:
    from accounting.models import VATReturn

    assert isinstance(vat_return, VATReturn)

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=2 * cm,
        leftMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
        title=f'VAT Return {vat_return.period_start} to {vat_return.period_end}',
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'T',
        parent=styles['Heading1'],
        fontSize=14,
        spaceAfter=12,
        alignment=1,
    )
    h2 = ParagraphStyle('H2', parent=styles['Heading2'], fontSize=11, spaceBefore=10, spaceAfter=6)
    body = styles['Normal']
    story = []

    story.append(Paragraph('VAT RETURN SUMMARY (GRA-STYLE)', title_style))
    story.append(Paragraph(
        '<i>Generated from transaction tax data. VAT-like amounts only in net calculation.</i>',
        body,
    ))
    story.append(Spacer(1, 0.4 * cm))

    scope = vat_return.business.name if vat_return.business else 'All businesses'
    tin = vat_return.taxpayer_snapshot_tin or (vat_return.business.tin_number if vat_return.business else '') or '—'
    name = vat_return.taxpayer_snapshot_name or scope

    info_data = [
        ['Taxpayer / scope', name],
        ['TIN (snapshot)', tin],
        ['Period', f'{vat_return.period_start} to {vat_return.period_end}'],
        ['Period type', vat_return.get_period_type_display()],
        ['Business scope', scope],
        ['VAT registration no.', vat_return.vat_registration_number or '—'],
        ['Supplier invoice required for input VAT', 'Yes' if vat_return.require_supplier_invoice_for_input else 'No'],
    ]
    t_info = Table(info_data, colWidths=[5 * cm, 11 * cm])
    t_info.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 9),
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f0f0f0')),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.grey),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    story.append(t_info)
    story.append(Spacer(1, 0.5 * cm))

    story.append(Paragraph('1. Supply values (snapshot at generation)', h2))
    snap_data = [
        ['Total sales (incl. all treatments)', _money(vat_return.snapshot_total_sales_amount)],
        ['Taxable supplies (standard-rated, net of line discount)', _money(vat_return.snapshot_taxable_supplies)],
        ['Exempt / zero-rated sales', _money(vat_return.snapshot_exempt_zero_rated_sales)],
        ['Purchase goods value (movements in scope)', _money(vat_return.snapshot_total_purchase_cost)],
    ]
    t_snap = Table(snap_data, colWidths=[8 * cm, 8 * cm])
    t_snap.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 9),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.grey),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
    ]))
    story.append(t_snap)
    story.append(Spacer(1, 0.4 * cm))

    story.append(Paragraph('2. Output taxes (standard-rated sales)', h2))
    out_data = [
        ['Output VAT (VAT-like)', _money(vat_return.output_vat)],
        ['NHIL-style levies', _money(vat_return.output_vat_nhil)],
        ['GETFund / COVID-style levies', _money(vat_return.output_vat_getfund)],
        ['Other levies', _money(vat_return.output_levies_other)],
    ]
    t_out = Table(out_data, colWidths=[8 * cm, 8 * cm])
    t_out.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 9),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.grey),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
    ]))
    story.append(t_out)
    story.append(Spacer(1, 0.4 * cm))

    story.append(Paragraph('3. Input VAT (recoverable)', h2))
    inp_data = [
        ['Input VAT — inventory / purchases', _money(vat_return.input_vat_inventory)],
        ['Input VAT — approved expenses', _money(vat_return.input_vat_expenses)],
        ['Total input VAT (used for net)', _money(vat_return.input_vat)],
        ['Other purchase taxes (non–VAT-like, informational)', _money(vat_return.other_input_taxes)],
    ]
    t_inp = Table(inp_data, colWidths=[8 * cm, 8 * cm])
    t_inp.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 9),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.grey),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
    ]))
    story.append(t_inp)
    story.append(Spacer(1, 0.4 * cm))

    story.append(Paragraph('4. VAT summary', h2))
    net = vat_return.net_vat_payable or Decimal('0')
    adj = vat_return.adjustments_total or Decimal('0')
    final = net + adj
    sum_data = [
        ['Output VAT (VAT-like)', _money(vat_return.output_vat)],
        ['Less: Total input VAT', _money(vat_return.input_vat)],
        ['Net VAT (before adjustments)', _money(net)],
        ['Adjustments (penalties, prior period, etc.)', _money(adj)],
        ['Final position (payable / credit)', _money(final)],
    ]
    t_sum = Table(sum_data, colWidths=[8 * cm, 8 * cm])
    t_sum.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 9),
        ('LINEABOVE', (0, -1), (-1, -1), 1, colors.black),
        ('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 10),
        ('GRID', (0, 0), (-1, -2), 0.25, colors.grey),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
    ]))
    story.append(t_sum)
    story.append(Spacer(1, 0.6 * cm))

    story.append(Paragraph('5. Declaration', h2))
    decl = []
    if vat_return.declared_by_name:
        decl.append(f"Declared by: {vat_return.declared_by_name}")
    if vat_return.declared_at:
        decl.append(f"Declared at: {vat_return.declared_at.strftime('%Y-%m-%d %H:%M')}")
    if not decl:
        decl.append('Not yet declared in system.')
    story.append(Paragraph('<br/>'.join(decl), body))
    if vat_return.notes:
        story.append(Spacer(1, 0.3 * cm))
        story.append(Paragraph(f'<b>Notes:</b> {vat_return.notes}', body))

    doc.build(story)
    return buf.getvalue()
