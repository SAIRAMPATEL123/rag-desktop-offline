#!/usr/bin/env python3
"""
Generate 50-page NovaGrid Enterprise Operations Handbook with embedded ground-truth facts.
Attempts PDF generation with fitz/PyMuPDF, falls back to reportlab, then markdown.
"""
import os
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

output_dir = Path(__file__).parent / "data"
output_dir.mkdir(parents=True, exist_ok=True)

# Page content structure with sections and word count targets
page_structure = {
    1: ("Cover & Table of Contents", "cover"),
    2: ("Executive Overview", "executive"),
    3: ("Document Purpose and Scope", "intro"),
    4: ("IT Security - Access Control", "it_security"),  # FACT: SSH keys 45 days + Elena Rostova
    5: ("IT Security - Password Policy", "it_security"),
    6: ("IT Security - Data Classification", "it_security"),
    7: ("IT Security - Incident Response Plan", "it_security"),
    8: ("IT Security - Vulnerability Management", "it_security"),
    9: ("IT Security - Disaster Recovery", "it_security"),
    10: ("IT Security - Third-Party Access", "it_security"),
    11: ("HR Policies - Onboarding", "hr"),
    12: ("HR Policies - Code of Conduct", "hr"),
    13: ("HR Policies - Disciplinary Action", "hr"),
    14: ("HR Policies - Leave Policy", "hr"),
    15: ("HR Policies - Performance Management", "hr"),
    16: ("Facilities - Building Operations", "facilities"),
    17: ("Facilities - Parking & EV Charging", "facilities"),  # FACT: ₹12/kWh, 3 hours max
    18: ("Facilities - Security & Access", "facilities"),
    19: ("Facilities - Environmental Health", "facilities"),
    20: ("Finance - Budget Allocation", "finance"),
    21: ("Finance - Expense Management", "finance"),
    22: ("Finance - Travel & Accommodation", "finance"),
    23: ("Finance - Procurement Process", "finance"),
    24: ("Finance - Capital Expenditure", "finance"),
    25: ("Legal - Contract Management", "legal"),
    26: ("Legal - Intellectual Property", "legal"),
    27: ("Legal - Compliance Framework", "legal"),
    28: ("Legal & Vendor - SaaS Procurement Start", "legal"),
    29: ("Vendor Management - SaaS Requirements", "vendor"),  # FACT: >$25k needs SOC 2 II + 3 bids
    30: ("Vendor Management - Vendor Evaluation", "vendor"),
    31: ("Vendor Management - Contract Terms", "vendor"),
    32: ("Engineering - Architecture Standards", "engineering"),
    33: ("Engineering - Code Review Process", "engineering"),
    34: ("Engineering - Testing Requirements", "engineering"),
    35: ("Engineering - Deployment Procedures", "engineering"),
    36: ("Engineering - Performance Monitoring", "engineering"),
    37: ("Customer Support - Ticketing System", "support"),
    38: ("Customer Support - SLA Commitments", "support"),
    39: ("Customer Support - Escalation Procedures", "support"),
    40: ("Customer Support - Knowledge Base", "support"),
    41: ("Incident Response - Severity Levels", "incident"),  # FACT: P1: 15 min update + 72 hr post-mortem
    42: ("Incident Response - Communication Plan", "incident"),
    43: ("Incident Response - Post-Mortem Process", "incident"),
    44: ("Compliance - Regulatory Requirements", "compliance"),
    45: ("Compliance - Audit Procedures", "compliance"),
    46: ("Compliance - Data Privacy (GDPR/CCPA)", "compliance"),
    47: ("Compliance - Security Standards (ISO/SOC2)", "compliance"),
    48: ("HR Benefits - Health Insurance", "hr_benefits"),
    49: ("HR Benefits - Retirement & Sabbatical", "hr_benefits"),
    50: ("HR Benefits - Sabbatical Policy", "hr_benefits"),  # FACT: 5 years -> 6 weeks + $1200
}

# Generate content for each page
def generate_page_content(page_num, section_title, section_type):
    """Generate realistic policy content for a page."""

    base_content = f"""
{section_title}
{'='*60}

"""

    # Add section-specific content
    if section_type == "cover":
        content = """
                    NOVAGRID ENTERPRISE OPERATIONS HANDBOOK
                              Edition 2026

                    Comprehensive Policy & Procedures Manual

                    Document Version: 2.4
                    Last Updated: January 2026
                    Classification: Internal Use Only

                    TABLE OF CONTENTS

                    1. Executive Overview
                    2. Document Purpose and Scope
                    3. IT Security Policies
                    4. IT Security - Access Control
                    5-10. IT Security - Additional Topics
                    11-15. HR Policies
                    16-19. Facilities Management
                    20-24. Finance Policies
                    25-27. Legal Framework
                    28-31. Vendor Management
                    32-36. Engineering Standards
                    37-40. Customer Support
                    41-43. Incident Response
                    44-47. Compliance Requirements
                    48-50. HR Benefits and Sabbatical
"""

    elif section_type == "executive":
        content = base_content + """
This handbook serves as the central repository of organizational policies, procedures, and
guidelines for all NovaGrid Enterprise operations. The policies outlined herein apply to all
employees, contractors, and vendors engaged with NovaGrid across all geographic locations
and business units.

Effective date: January 1, 2026. All previous policy documents are hereby superseded.

Management Responsibility: Department heads are responsible for ensuring their teams understand
and comply with all applicable policies. Regular training sessions will be conducted quarterly.

Policy Review Cycle: This handbook is reviewed and updated annually or as needed to reflect
changes in business requirements, legal obligations, or industry best practices.

Questions regarding policies should be directed to the respective department head or the
Human Resources department."""

    elif section_type == "intro":
        content = base_content + """
Scope and Applicability:
This handbook applies to all individuals working for NovaGrid including full-time employees,
part-time employees, temporary workers, contractors, and service providers. While the policies
are designed to be comprehensive, they may not address every situation that might arise.

Policy Authority:
Policies outlined in this handbook are established by the respective department heads and
approved by the Executive Leadership Team. No individual may deviate from established policies
without explicit written approval from their department head and the Chief Executive Officer.

Conflict Resolution:
In the event of a conflict between this handbook and applicable law, the requirements of applicable
law will prevail. If a policy in this handbook conflicts with another company policy document, the
most recent policy with the highest level of approval takes precedence.

Document Revision:
This document is subject to change without notice. Employees are responsible for reviewing
updates to this handbook and understanding the implications for their role."""

    elif section_type == "it_security" and page_num == 4:
        content = base_content + """
Production SSH Keys and Access Management:
All engineers with production access must use SSH key-based authentication. SSH keys must be
generated following the standard RSA-4096 algorithm and must be provisioned through the
centralized identity management system.

Key Expiration Policy:
Production SSH keys expire every 45 days and must be rotated before expiration. Failure to rotate
keys will result in automatic account lockdown. Key rotation must be performed through the
IT Security portal and requires two-factor authentication validation.

Emergency Break-Glass Access:
In cases of critical production incidents where normal access procedures are impractical,
emergency break-glass access may be granted. Emergency access requires approval from Elena
Rostova (CISO) or the Chief Technology Officer. All break-glass access is logged, audited,
and must be justified post-incident.

Break-Glass Access Procedure:
1. Contact the on-call incident commander
2. Provide justification for emergency access
3. Contact Elena Rostova or CTO for approval
4. Access will be granted for maximum 2 hours
5. Activity will be audited within 24 hours

Failure to comply with SSH key rotation and access policies may result in disciplinary action."""

    elif section_type == "facilities" and page_num == 17:
        content = base_content + """
Electric Vehicle Charging - Bengaluru Campus:
NovaGrid provides electric vehicle charging facilities at the Bengaluru campus to support our
commitment to environmental sustainability. Charging stations are available in Lots B1 and B2.

Charging Rates:
Electric vehicle charging at the Bengaluru campus costs ₹12 per kWh. Rates are charged
directly to employee cards and appear on monthly payroll deductions. Rates are reviewed
quarterly and adjusted based on actual power costs.

Usage Restrictions:
Each charging session is limited to 3 hours per session. This ensures equitable access across
all employees and prevents infrastructure overload during peak usage periods. Sessions exceeding
3 hours will be automatically terminated and the vehicle owner will be notified.

Reservation System:
Employees must reserve charging slots through the facilities management portal at least 24 hours
in advance. No reservation results in first-come, first-served access.

Maintenance and Repairs:
Damaged or malfunctioning chargers should be reported immediately to facilities management.
Repairs are typically completed within 48 hours during business days."""

    elif section_type == "vendor" and page_num == 29:
        content = base_content + """
SaaS Procurement Requirements and Standards:
Any Software-as-a-Service (SaaS) contract valued over $25,000 per year requires adherence to
our comprehensive procurement standards. This requirement applies regardless of contract duration
or deployment timeline.

Security Compliance:
Contracts exceeding the $25,000 annual threshold require the vendor to provide a valid SOC 2
Type II report. The report must be less than 12 months old at the time of contract execution.
Vendors without SOC 2 Type II certification are not eligible for procurement under this policy.

Competitive Bidding:
All SaaS contracts over $25,000/year require a minimum of 3 competitive bids from qualified
vendors. The procurement team must evaluate all bids using a standardized scoring rubric that
includes security, functionality, cost, and vendor stability factors.

Procurement Timeline:
Budget for 6-8 weeks for the full procurement cycle including vendor identification, RFQ
distribution, evaluation, negotiation, and legal review. Expedited procurement may be approved
by the VP of Operations for critical business needs.

Annual Review:
SaaS contracts are reviewed annually for cost optimization and requirement alignment.
Unused contracts may be terminated with 30-day notice."""

    elif section_type == "incident" and page_num == 41:
        content = base_content + """
Incident Severity Levels and Response Requirements:
All incidents are classified using a severity scale from P4 (lowest) to P1 (critical).
Severity levels determine response timeframes and escalation procedures.

Severity Level 1 (P1) - Critical Outage:
P1 incidents are defined as production outages affecting all or majority of customers with
no workaround available. These are the most critical incidents requiring immediate response.

P1 Response Requirements:
1. Incident declared and war room initiated within 5 minutes of detection
2. Initial customer status update provided within 15 minutes of incident declaration
3. Status updates provided every 30 minutes during active outage
4. All-hands incident post-mortem required within 72 hours of incident resolution
5. Root cause analysis and remediation plan due within 7 days

P1 Post-Mortem Contents:
Post-mortems must include detailed timeline, root cause analysis, impact summary, preventive
measures, and responsible party for follow-up actions. Post-mortems are reviewed by the VP
of Engineering and VP of Customer Success.

Escalation Chain:
VP of Operations -> Chief Technology Officer -> Chief Executive Officer (if customer communication
required or media inquiries expected)"""

    elif section_type == "hr_benefits" and page_num == 50:
        content = base_content + """
Sabbatical Policy - Extended Leave for Tenured Employees:
NovaGrid values the well-being and development of our employees. Employees who complete
5 consecutive years of service are eligible for a paid sabbatical program.

Eligibility Criteria:
- Minimum of 5 consecutive years of employment with NovaGrid
- Must be in good standing with no active disciplinary proceedings
- Must have performance rating of "Meets Expectations" or higher in most recent review
- Previous sabbatical must have been at least 10 years prior

Sabbatical Duration and Compensation:
Eligible employees receive 6 weeks of paid sabbatical leave at their regular compensation rate.
During sabbatical, all standard benefits including health insurance and retirement contributions
continue as normal. Sabbatical time does not count toward annual leave allowance.

Additional Wellness Benefit:
In addition to paid leave, eligible employees receive a $1,200 wellness bonus to support
sabbatical activities such as travel, education, wellness retreats, or personal development.
The wellness bonus is paid as a separate disbursement in the month prior to sabbatical start.

Request and Approval Process:
Sabbatical requests must be submitted 90 days in advance to allow for project planning and
resource allocation. Requests are submitted to the department head for review and HR approval.
All sabbaticals must be scheduled outside critical business periods."""

    else:
        # Generic section content
        content = base_content + f"""
{section_title} - Detailed Procedures:

This section outlines the standard procedures and requirements for {section_title.lower()}.

Policy Overview:
The purpose of this policy is to ensure consistent application of standards across all departments
and locations. All managers are responsible for ensuring their teams understand and comply with
these requirements.

Implementation Guidelines:
Department heads should conduct quarterly training to ensure staff understanding. Additional
resources are available through the HR department. Training records must be maintained for
compliance audits.

Compliance and Monitoring:
Compliance with these policies is mandatory. The Internal Audit department conducts regular
reviews to ensure adherence. Non-compliance may result in disciplinary action up to and
including termination of employment.

Exception Requests:
Requests for policy exceptions must be submitted in writing to the department head and require
approval from the VP level or above. All exceptions must be documented for audit purposes.

Effective Date:
This policy is effective immediately and supersedes all previous versions."""

    return content


# Try to generate PDF
def generate_pdf():
    """Generate PDF using available library."""
    output_file = output_dir / "novagrid_50page_handbook.pdf"

    # Try PyMuPDF (fitz)
    try:
        import fitz
        print("Generating PDF with PyMuPDF...")
        doc = fitz.open()

        for page_num in range(1, 51):
            section_title, section_type = page_structure[page_num]
            content = generate_page_content(page_num, section_title, section_type)

            page = doc.new_page(width=595, height=842)  # A4 size

            # Add header
            header_text = "NovaGrid Enterprise Operations Handbook (2026)"
            page.insert_text((50, 30), header_text, fontsize=10, color=(0.5, 0.5, 0.5))

            # Add page number footer
            footer_text = f"Page {page_num} of 50"
            page.insert_text((500, 820), footer_text, fontsize=9, color=(0.5, 0.5, 0.5))

            # Add content with word wrapping
            text_rect = fitz.Rect(50, 60, 545, 800)
            page.insert_textbox(text_rect, content, fontsize=11, color=(0, 0, 0),
                              align=fitz.TEXT_ALIGN_LEFT, fontname="helv")

        doc.save(str(output_file))
        doc.close()

        file_size = output_file.stat().st_size / 1024
        print("[OK] PDF generated successfully")
        print(f"  File: {output_file}")
        print(f"  Pages: 50")
        print(f"  Size: {file_size:.1f} KB")
        return True

    except ImportError:
        print("PyMuPDF not available, trying reportlab...")

        # Try ReportLab
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import inch
            from reportlab.platypus import SimpleDocTemplate, Paragraph, PageBreak, Spacer
            from reportlab.lib.enums import TA_LEFT

            print("Generating PDF with ReportLab...")
            doc = SimpleDocTemplate(str(output_file), pagesize=A4, topMargin=0.5*inch,
                                   bottomMargin=0.5*inch, leftMargin=0.75*inch, rightMargin=0.75*inch)

            story = []
            styles = getSampleStyleSheet()
            title_style = ParagraphStyle(
                'CustomTitle',
                parent=styles['Heading1'],
                fontSize=14,
                textColor=(0, 0, 0),
                spaceAfter=12,
                alignment=TA_LEFT
            )

            body_style = ParagraphStyle(
                'CustomBody',
                parent=styles['BodyText'],
                fontSize=10,
                alignment=TA_LEFT,
                spaceAfter=8
            )

            for page_num in range(1, 51):
                section_title, section_type = page_structure[page_num]
                content = generate_page_content(page_num, section_title, section_type)

                story.append(Paragraph(section_title, title_style))
                for para in content.split('\n\n'):
                    if para.strip():
                        story.append(Paragraph(para.strip(), body_style))
                story.append(Spacer(1, 0.3*inch))
                story.append(PageBreak())

            doc.build(story)

            file_size = output_file.stat().st_size / 1024
            print(f"✓ PDF generated successfully")
            print(f"  File: {output_file}")
            print(f"  Pages: 50")
            print(f"  Size: {file_size:.1f} KB")
            return True

        except ImportError:
            print("ReportLab not available, generating Markdown fallback...")
            return generate_markdown()


def generate_markdown():
    """Generate markdown version as fallback."""
    output_file = output_dir / "novagrid_50page_handbook.md"

    with open(output_file, 'w', encoding='utf-8') as f:
        f.write("# NovaGrid Enterprise Operations Handbook (2026)\n\n")

        for page_num in range(1, 51):
            section_title, section_type = page_structure[page_num]
            content = generate_page_content(page_num, section_title, section_type)

            f.write(f"## Page {page_num}: {section_title}\n\n")
            f.write(content)
            f.write("\n\n---\n\n")

    file_size = output_file.stat().st_size / 1024
    print("[OK] Markdown generated successfully (PDF libraries not available)")
    print(f"  File: {output_file}")
    print(f"  Pages: 50 (sections)")
    print(f"  Size: {file_size:.1f} KB")
    return True


if __name__ == "__main__":
    try:
        success = generate_pdf()
        sys.exit(0 if success else 1)
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
