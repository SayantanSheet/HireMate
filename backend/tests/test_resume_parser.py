import pytest
from pypdf import PdfWriter

from app.agents.resume_parser import ResumeError, parse_resume, read_pdf_text
from app.schemas import Experience, Profile, Project

RESUME = """Asha Roy
Skills: Python, FastAPI, MongoDB, Docker
Experience: Data Analyst at Acme Corp (2021-2023)
 - Built dashboards used by 40 people
Projects: ChatBot - a Groq chatbot using LangGraph
"""


def test_parses_and_keeps_grounded_facts(fake_llm):
    llm = fake_llm(Profile(
        name="Asha Roy", skills=["Python", "FastAPI"],
        experience=[Experience(role="Data Analyst", company="Acme Corp", years="2021-2023",
                               achievements=["Built dashboards used by 40 people"])],
    ))
    p = parse_resume(RESUME, models=[llm])
    assert p.name == "Asha Roy"
    assert p.skills == ["Python", "FastAPI"]
    assert p.experience[0].achievements == ["Built dashboards used by 40 people"]
    # the resume text was sent to the model
    assert "Acme Corp" in llm.calls[0][1].content


def test_code_lock_removes_invented_facts(fake_llm):
    """The fake model 'hallucinates'. The code must delete every invented item."""
    llm = fake_llm(Profile(
        name="Asha Roy",
        skills=["Python", "Kubernetes"],                      # Kubernetes is NOT in the resume
        experience=[
            Experience(role="Analyst", company="Acme Corp",
                       achievements=["Built dashboards used by 40 people",
                                     "Increased revenue by 300%"]),  # invented number
            Experience(role="CTO", company="Google"),          # invented company
        ],
        projects=[Project(name="ChatBot", technologies=["LangGraph", "React"],
                          link="https://github.com/fake")],    # invented tech + link
    ))
    p = parse_resume(RESUME, models=[llm])
    assert p.skills == ["Python"]
    assert [e.company for e in p.experience] == ["Acme Corp"]
    assert p.experience[0].achievements == ["Built dashboards used by 40 people"]
    assert p.projects[0].technologies == ["LangGraph"]
    assert p.projects[0].link is None


def test_whitespace_and_case_do_not_matter(fake_llm):
    llm = fake_llm(Profile(skills=["machine learning"]))
    p = parse_resume("Skills: Machine\n   Learning, SQL", models=[llm])
    assert p.skills == ["machine learning"]


def test_empty_text_is_rejected(fake_llm):
    with pytest.raises(ResumeError):
        parse_resume("   ", models=[fake_llm(Profile())])


def test_pdf_without_text_is_rejected(tmp_path):
    path = tmp_path / "scan.pdf"
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    with open(path, "wb") as f:
        w.write(f)
    with pytest.raises(ResumeError, match="no selectable text"):
        read_pdf_text(path)


def test_non_pdf_is_rejected(tmp_path):
    path = tmp_path / "resume.docx"
    path.write_text("x")
    with pytest.raises(ResumeError):
        read_pdf_text(path)
