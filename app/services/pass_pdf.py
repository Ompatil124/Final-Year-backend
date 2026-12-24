import io
import qrcode
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle


def generate_pass_pdf(
    token_code: str,
    pass_ref_code: str,
    service_name: str,
    org_name: str,
    counter_num: str,
    user_name: str
) -> bytes:
    """
    Generates a printable PDF Digital Queue Pass with QR Code.
    """
    pdf_buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        pdf_buffer,
        pagesize=letter,
        rightMargin=40,
        leftMargin=40,
        topMargin=40,
        bottomMargin=40
    )

    # 1. Generate QR Code image in memory
    # Only the code, never a link: a phone camera would open a link in the browser
    qr_payload = pass_ref_code
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2
    )
    qr.add_data(qr_payload)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="black", back_color="white")
    
    img_buffer = io.BytesIO()
    qr_img.save(img_buffer, format="PNG")
    img_buffer.seek(0)

    # 2. Build Document Flowables
    styles = getSampleStyleSheet()
    
    title_style = ParagraphStyle(
        'PassTitle',
        parent=styles['Heading1'],
        fontSize=24,
        textColor=colors.HexColor("#7c2d12"),
        alignment=1, # Center
        spaceAfter=10
    )
    
    subtitle_style = ParagraphStyle(
        'PassSubTitle',
        parent=styles['Normal'],
        fontSize=12,
        textColor=colors.HexColor("#4b5563"),
        alignment=1,
        spaceAfter=20
    )

    token_style = ParagraphStyle(
        'TokenBig',
        parent=styles['Heading1'],
        fontSize=42,
        textColor=colors.HexColor("#b45309"),
        alignment=1,
        spaceAfter=15
    )

    elements = []
    
    elements.append(Paragraph("CivicQueue Digital Pass", title_style))
    elements.append(Paragraph(f"{org_name} · {service_name}", subtitle_style))
    elements.append(Paragraph(token_code, token_style))

    # Add QR code image
    reportlab_img = Image(img_buffer, width=140, height=140)
    elements.append(reportlab_img)
    elements.append(Spacer(1, 15))

    # Details Table
    data = [
        ["Pass Reference:", pass_ref_code],
        ["Holder Name:", user_name],
        ["Assigned Station:", f"Counter {counter_num}"],
        ["Location:", "Ground Floor · Main Administrative Hall"],
        ["Status:", "Active / Valid for Today"]
    ]

    t = Table(data, colWidths=[150, 250])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#fef3c7")),
        ('TEXTCOLOR', (0,0), (-1,-1), colors.HexColor("#1f2937")),
        ('ALIGN', (0,0), (-1,-1), 'LEFT'),
        ('FONTNAME', (0,0), (-1,-1), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 10),
        ('BOTTOMPADDING', (0,0), (-1,-1), 8),
        ('GRID', (0,0), (-1,-1), 1, colors.HexColor("#fde68a"))
    ]))
    
    elements.append(t)
    doc.build(elements)
    
    pdf_buffer.seek(0)
    return pdf_buffer.getvalue()
