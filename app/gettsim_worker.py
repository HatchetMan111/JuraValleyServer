"""GETTSIM-Worker – läuft im separaten GETTSIM-venv (Python >= 3.12).

Beispielhaushalt basierend auf dem offiziellen GETTSIM-Tutorial
(`docs/tutorials/simple_example.ipynb`, ttsim-dev/gettsim, AGPL-3.0).
Wird von app/taxcalc.py per JSON (stdin/stdout) aufgerufen.
"""
from __future__ import annotations

import json
import sys


def _fail(msg: str) -> None:
    print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
    raise SystemExit(0)


def _build_household(payload: dict):
    import pandas as pd

    year = int(payload.get("year") or 2025)
    married = str(payload.get("marital_status") or "single") == "married"
    children = max(0, min(int(payload.get("children") or 0), 4))
    gross1 = max(0.0, float(payload.get("gross1") or 0))
    gross2 = max(0.0, float(payload.get("gross2") or 0)) if married else 0.0
    capital = max(0.0, float(payload.get("capital") or 0))

    adults = 2 if married else 1
    rows: dict[str, list] = {key: [] for key in (
        "age", "age_in_months", "working_hours", "disability_grade",
        "birth_year", "birth_month", "birth_day", "hh_id", "p_id",
        "self_employed", "income_from_self_employment", "income_from_rent",
        "income_from_employment", "income_from_forest_and_agriculture",
        "income_from_capital", "income_from_other_sources",
        "contribution_to_private_pension_insurance", "childcare_expenses",
        "person_that_pays_childcare_expenses", "joint_taxation",
        "contribution_private_health_insurance", "has_children",
        "single_parent", "is_child", "spouse_id", "parent_id_1",
        "parent_id_2", "in_training", "id_recipient_child_allowance",
    )}
    incomes = [gross1, gross2]
    for i in range(adults):
        rows["age"].append(35)
        rows["age_in_months"].append(420)
        rows["working_hours"].append(40.0 if incomes[i] > 0 else 0.0)
        rows["disability_grade"].append(0)
        rows["birth_year"].append(year - 35)
        rows["birth_month"].append(1)
        rows["birth_day"].append(1)
        rows["hh_id"].append(0)
        rows["p_id"].append(i)
        rows["self_employed"].append(False)
        rows["income_from_self_employment"].append(0.0)
        rows["income_from_rent"].append(0.0)
        rows["income_from_employment"].append(round(incomes[i] / 12.0, 2))
        rows["income_from_forest_and_agriculture"].append(0.0)
        rows["income_from_capital"].append(round(capital / 12.0, 2) if i == 0 else 0.0)
        rows["income_from_other_sources"].append(0.0)
        rows["contribution_to_private_pension_insurance"].append(0.0)
        rows["childcare_expenses"].append(0.0)
        rows["person_that_pays_childcare_expenses"].append(-1)
        rows["joint_taxation"].append(married)
        rows["contribution_private_health_insurance"].append(0.0)
        rows["has_children"].append(children > 0)
        rows["single_parent"].append(False)
        rows["is_child"].append(False)
        rows["spouse_id"].append((1 - i) if married else -1)
        rows["parent_id_1"].append(-1)
        rows["parent_id_2"].append(-1)
        rows["in_training"].append(False)
        rows["id_recipient_child_allowance"].append(-1)
    for c in range(children):
        pid = adults + c
        rows["age"].append(10)
        rows["age_in_months"].append(120)
        rows["working_hours"].append(0.0)
        rows["disability_grade"].append(0)
        rows["birth_year"].append(year - 10)
        rows["birth_month"].append(1)
        rows["birth_day"].append(1)
        rows["hh_id"].append(0)
        rows["p_id"].append(pid)
        rows["self_employed"].append(False)
        rows["income_from_self_employment"].append(0.0)
        rows["income_from_rent"].append(0.0)
        rows["income_from_employment"].append(0.0)
        rows["income_from_forest_and_agriculture"].append(0.0)
        rows["income_from_capital"].append(0.0)
        rows["income_from_other_sources"].append(0.0)
        rows["contribution_to_private_pension_insurance"].append(0.0)
        rows["childcare_expenses"].append(0.0)
        rows["person_that_pays_childcare_expenses"].append(0)
        rows["joint_taxation"].append(False)
        rows["contribution_private_health_insurance"].append(0.0)
        rows["has_children"].append(False)
        rows["single_parent"].append(False)
        rows["is_child"].append(True)
        rows["spouse_id"].append(-1)
        rows["parent_id_1"].append(0)
        rows["parent_id_2"].append(1 if married else -1)
        rows["in_training"].append(False)
        rows["id_recipient_child_allowance"].append(0)
    return pd.DataFrame(rows)


TT_TARGETS = {
    "einkommensteuer": {"betrag_m_sn": "income_tax_m"},
    "sozialversicherung": {
        "pflege": {
            "beitrag": {
                "betrag_versicherter_m": "long_term_care_insurance_contribution_m"
            }
        },
        "kranken": {
            "beitrag": {"betrag_versicherter_m": "health_insurance_contribution_m"}
        },
        "rente": {
            "beitrag": {"betrag_versicherter_m": "pension_insurance_contribution_m"}
        },
        "arbeitslosen": {
            "beitrag": {
                "betrag_versicherter_m": "unemployment_insurance_contribution_m"
            }
        },
    },
}

TARGET_LABELS = [
    "income_tax_m",
    "long_term_care_insurance_contribution_m",
    "health_insurance_contribution_m",
    "pension_insurance_contribution_m",
    "unemployment_insurance_contribution_m",
]

MAPPER = {
    "alter": "age",
    "alter_monate": "age_in_months",
    "arbeitsstunden_w": "working_hours",
    "behinderungsgrad": "disability_grade",
    "geburtsjahr": "birth_year",
    "geburtsmonat": "birth_month",
    "geburtstag": "birth_day",
    "hh_id": "hh_id",
    "p_id": "p_id",
    "einnahmen": {
        "bruttolohn_m": "income_from_employment",
        "kapitalerträge_m": "income_from_capital",
        "zurückgezahlte_lohn_und_einkommensersatzleistungen_m": 0.0,
        "renten": {
            "aus_berufsständischen_versicherungen_m": 0.0,
            "betriebliche_altersvorsorge_m": 0.0,
            "basisrente_m": 0.0,
            "geförderte_private_vorsorge_m": 0.0,
            "sonstige_private_vorsorge_m": 0.0,
        },
    },
    "einkommensteuer": {
        "einkünfte": {
            "ist_hauptberuflich_selbstständig": "self_employed",
            "aus_gewerbebetrieb": {"betrag_m": "income_from_self_employment"},
            "aus_nichtselbstständiger_arbeit": {
                "tatsächliche_werbungskosten_y": 0.0,
            },
            "aus_vermietung_und_verpachtung": {"betrag_m": "income_from_rent"},
            "aus_forst_und_landwirtschaft": {
                "betrag_m": "income_from_forest_and_agriculture"
            },
            "aus_selbstständiger_arbeit": {"betrag_m": "income_from_self_employment"},
            "sonstige": {
                "alle_weiteren_m": "income_from_other_sources",
                "rente": {
                    "alter_beginn_leistungsbezug_sonstige_private_vorsorge": 65,
                },
            },
        },
        "abzüge": {
            "beitrag_private_rentenversicherung_m": (
                "contribution_to_private_pension_insurance"
            ),
            "kinderbetreuungskosten_m": "childcare_expenses",
            "p_id_kinderbetreuungskostenträger": "person_that_pays_childcare_expenses",
        },
        "gemeinsam_veranlagt": "joint_taxation",
    },
    "elterngeld": {"betrag_m": 0.0},
    "sozialversicherung": {
        "arbeitslosen": {
            "betrag_m": 0.0,
            "kurzarbeitergeld_m": 0.0,
            "insolvenzgeld_m": 0.0,
        },
        "unfall": {"verletztengeld_m": 0.0},
        "rente": {
            "jahr_renteneintritt": 2080,
            "bezieht_altersrente": False,
            "altersrente": {
                "betrag_m": 0.0,
            },
            "erwerbsminderung": {
                "betrag_m": 0.0,
            },
            "grundrente": {
                "betrag_m": 0.0,
            },
            "verzichtet_auf_versicherungsfreiheit_wegen_alters": False,
            "verzichtet_auf_versicherungsfreiheit_wegen_geringfügiger_beschäftigung": False,
        },
        "kranken": {
            "beitrag": {"privat_versichert": "contribution_private_health_insurance"},
            "krankengeld_m": 0.0,
            "mutterschaftsgeld_m": 0.0,
        },
        "pflege": {"beitrag": {"hat_kinder": "has_children"}},
    },
    "familie": {
        "alleinerziehend": "single_parent",
        "kind": "is_child",
        "p_id_ehepartner": "spouse_id",
        "p_id_elternteil_1": "parent_id_1",
        "p_id_elternteil_2": "parent_id_2",
    },
    "kindergeld": {
        "in_ausbildung": "in_training",
        "p_id_empfänger": "id_recipient_child_allowance",
    },
}


def _to_lists(result) -> dict[str, list[float]]:
    import pandas as pd

    if isinstance(result, pd.DataFrame):
        data: dict[str, list[float]] = {}
        columns = {str(col): col for col in result.columns}
        for label in TARGET_LABELS:
            if label in columns:
                data[label] = [float(v) for v in result[columns[label]].tolist()]
        if data:
            return data
        # Fallback: Spaltennamen enthielten verschachtelte Pfade
        for label in TARGET_LABELS:
            for name, col in columns.items():
                if name.endswith(label):
                    data[label] = [float(v) for v in result[col].tolist()]
        return data
    if isinstance(result, pd.Series):
        return {label: [float(result[label])] for label in TARGET_LABELS if label in result.index}
    return {}


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception as exc:
        _fail(f"Ungültige Eingabe: {exc}")
        return
    try:
        from gettsim import InputData, MainTarget, TTTargets, main as gettsim_main
    except Exception as exc:
        _fail(f"GETTSIM konnte nicht importiert werden: {exc}")
        return
    try:
        year = int(payload.get("year") or 2025)
        data = _build_household(payload)
        result = gettsim_main(
            policy_date_str=f"{year}-01-01",
            input_data=InputData.df_and_mapper(df=data, mapper=MAPPER),
            main_target=MainTarget.results.df_with_mapper,
            tt_targets=TTTargets.tree(TT_TARGETS),
            include_warn_nodes=False,
        )
        lists = _to_lists(result)
        if not lists:
            _fail(f"Unerwartetes GETTSIM-Ergebnisformat: {type(result).__name__}")
            return
        sums = {label: round(sum(values), 2) for label, values in lists.items()}
        adults = 2 if str(payload.get("marital_status") or "single") == "married" else 1
        gross = float(payload.get("gross1") or 0) + (
            float(payload.get("gross2") or 0) if adults == 2 else 0.0
        )
        income_tax = round(sums.get("income_tax_m", 0) * 12, 2)
        contributions = {
            "kranken": round(sums.get("health_insurance_contribution_m", 0) * 12, 2),
            "pflege": round(sums.get("long_term_care_insurance_contribution_m", 0) * 12, 2),
            "rente": round(sums.get("pension_insurance_contribution_m", 0) * 12, 2),
            "arbeitslosen": round(sums.get("unemployment_insurance_contribution_m", 0) * 12, 2),
        }
        total_social = round(sum(contributions.values()), 2)
        net = round(gross - income_tax - total_social, 2)
        print(json.dumps({
            "ok": True,
            "year": year,
            "marital_status": "married" if adults == 2 else "single",
            "children": int(payload.get("children") or 0),
            "gross": round(gross, 2),
            "income_tax": income_tax,
            "solidarity_surcharge_included": True,
            "contributions": contributions,
            "social_total": total_social,
            "net": net,
            "monthly_net": round(net / 12, 2),
            "monthly_income_tax": round(income_tax / 12, 2),
            "monthly_social": round(total_social / 12, 2),
        }, ensure_ascii=False))
    except Exception as exc:
        _fail(f"GETTSIM-Berechnung fehlgeschlagen: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
