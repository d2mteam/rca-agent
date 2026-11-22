from rca.openrca.cases import Case, Fault
from rca.openrca.statistical import Finding, answer


def _case(faults: int) -> Case:
    fault = Fault(time=0, component="x", reason="y", level="pod")
    return Case("bank-000", "task_7", "", frozenset({"time", "component", "reason"}), 0, 1800, (fault,) * faults)


def test_answer_takes_top_series_on_distinct_components_and_names_no_reason():
    findings = [Finding("Tomcat01", "a", 9.0, 1614839400 + 600, 1, 0), Finding("Tomcat01", "b", 8.0, 1614839400, 1, 0),
                Finding("Mysql02", "c", 7.0, 1614839400 + 60, 1, 0)]
    answers = answer(_case(2), findings)
    assert [(a.component, a.reason) for a in answers] == [("Mysql02", ""), ("Tomcat01", "")]  # ordered by onset
    assert answers[0].time == "2021-03-04 14:31:00"
