"""
=========================================================
Learning Report Automation

Module:
    company_sheet_mapping.py

Purpose:
    Maps participant master company names to
    worksheet names in the Learning Report template.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

COMPANY_SHEET_MAPPING = {

    "Aon": "Aon",

    "Bosch": "Bosch",

    "Cisco IT": "Cisco IT",

    "CME Group": "CME Group",

    "Cognizant Technology Solutions":
        "Cognizant Technology Solutions",

    "CSGI": "CSGI",

    "Dell": "Dell",

    "Evernorth Health services":
        "Evernorth Health services",

    "Lenovo": "Lenovo",

    "Reckitt Benckiser":
        "Reckitt Benckiser",

    "SLB": "SLB",

    "Unisys": "Unisys",

    "MCO": "MCO",

    "Varian Medical System":
        "Varian Medical System",

    "Siemens Healthineers":
        "Siemens Healthineers",

    "First citizens india":
        "First citizens india",

    "Rimini Street":
        "Rimini Street",

    "Blackhawk Network":
        "Blackhawk Network",

    "Zensar Technologies":
        "Zensar Technologies",

    # Long worksheet names (Excel 31-character limit).
    # Values below are copied verbatim from the actual
    # worksheet titles in Company_Layout_Template.xlsx —
    # Excel's truncation is not a fixed-length rule, so
    # these cannot be derived programmatically and must
    # match the template exactly, including trailing
    # spaces where present.

    "Broadridge Financial Services India Private Limited":
        "Broadridge Financial Services",

    "EXL Service India Private Limited":
        "EXL Service India Private Limit",

    "Paychex IT Solutions India Pvt Ltd":
        "Paychex IT Solutions India Pvt ",

    "Siemens Technology and Services Private Limited":
        "Siemens Technology and Services",

    "HAVISOLUTIONS":
        "HAVISOLUTIONS",

    "Sopra Steria India":
        "Sopra Steria India",

    # Genzeon, IFI Tech Solution, Invesco, Samsung India Electronics
    # were added ahead of the WWRT Cohort 6 Aug'26 master refresh, in
    # preparation for their Phase 1 rollout - removed again 2026-09-21
    # (still 0 rows in `companies`, 0 actual participants; they were
    # inflating the report's company count and producing empty
    # worksheets in every generated output). Re-add both here and as
    # worksheets in Company_Layout_Template.xlsx once real Phase 1
    # participants actually exist for them.
}