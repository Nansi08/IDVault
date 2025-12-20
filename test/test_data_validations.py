from verilock import validators


def test_student_records_are_complete():
    issues = validators.validate_students()
    assert not issues, f"Student dataset issues: {[str(issue) for issue in issues]}"


def test_faculty_records_are_complete():
    issues = validators.validate_faculty()
    assert not issues, f"Faculty dataset issues: {[str(issue) for issue in issues]}"


def test_company_records_are_complete():
    issues = validators.validate_companies()
    assert not issues, f"Company dataset issues: {[str(issue) for issue in issues]}"


def test_contract_metadata_present():
    issues = validators.validate_contract_metadata()
    assert not issues, f"Contract metadata issues: {[str(issue) for issue in issues]}"


def test_required_templates_exist():
    expected_templates = [
        "index.html",
        "about.html",
        "features.html",
        "student_dashboard.html",
        "faculty_dashboard.html",
        "company_dashboard.html",
        "login_student.html",
        "login_faculty.html",
        "login_company.html",
        "signup_student.html",
        "signup_faculty.html",
        "signup_company.html",
    ]
    issues = validators.validate_templates(expected_templates)
    assert not issues, f"Missing templates: {[str(issue) for issue in issues]}"

