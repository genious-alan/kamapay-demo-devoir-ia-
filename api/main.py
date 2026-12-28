import os
from collections.abc import Mapping
from typing import Any

import psycopg
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


app = FastAPI(title="API KamaPay")


class DemandeTransaction(BaseModel):
    id_compte: int = Field(gt=0, le=2_147_483_647)
    montant_fcfa: int = Field(gt=0, le=9_223_372_036_854_775_807)
    reference_tx: str = Field(min_length=1, max_length=128)


def ouvrir_connexion() -> psycopg.Connection[Any]:
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "kamapay_demo"),
        user=os.getenv("POSTGRES_USER", "kamapay"),
        password=os.getenv("POSTGRES_PASSWORD", "kamapay_mdp"),
        row_factory=dict_row,
    )


def verifier_risque_fraude(
    compte: Mapping[str, Any], montant_fcfa: int
) -> str | None:
    if compte["changement_sim_recent"]:
        return "Changement récent de carte SIM"
    if montant_fcfa > 500_000:
        return "Montant supérieur au seuil autorisé"
    return None


def reponse_transaction(statut: str, contenu: Mapping[str, Any]) -> JSONResponse:
    codes_http = {
        "acceptee": 200,
        "refusee_risque": 403,
        "refusee_solde": 409,
    }
    code_http = codes_http.get(statut)
    if code_http is None:
        raise HTTPException(
            status_code=409, detail="Résultat de transaction indisponible"
        )
    return JSONResponse(status_code=code_http, content=dict(contenu))


def enregistrer_audit(
    connexion: psycopg.Connection[Any],
    demande: DemandeTransaction,
    decision: str,
    motif: str | None = None,
) -> None:
    connexion.execute(
        """
        INSERT INTO journal_audit
            (reference_tx, id_compte, montant_fcfa, decision, motif)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (
            demande.reference_tx,
            demande.id_compte,
            demande.montant_fcfa,
            decision,
            motif,
        ),
    )


def enregistrer_resultat(
    connexion: psycopg.Connection[Any],
    cle_idempotence: str,
    statut: str,
    contenu: Mapping[str, Any],
) -> JSONResponse:
    connexion.execute(
        """
        UPDATE cles_idempotence
        SET statut = %s, reponse_json = %s
        WHERE cle_idempotence = %s
        """,
        (statut, Jsonb(dict(contenu)), cle_idempotence),
    )
    return reponse_transaction(statut, contenu)


@app.post("/transactions")
def traiter_transaction(
    demande: DemandeTransaction,
    cle_idempotence: str = Header(
        min_length=1, max_length=255, alias="Idempotency-Key"
    ),
) -> JSONResponse:
    with ouvrir_connexion() as connexion:
        resultat_existant = connexion.execute(
            """
            SELECT statut, reponse_json
            FROM cles_idempotence
            WHERE cle_idempotence = %s
            """,
            (cle_idempotence,),
        ).fetchone()
        if resultat_existant is not None:
            if resultat_existant["reponse_json"] is None:
                raise HTTPException(
                    status_code=409,
                    detail="Cette clé de transaction est en cours de traitement",
                )
            return reponse_transaction(
                resultat_existant["statut"], resultat_existant["reponse_json"]
            )

        compte = connexion.execute(
            """
            SELECT id_compte, solde_fcfa, changement_sim_recent
            FROM comptes
            WHERE id_compte = %s
            FOR UPDATE
            """,
            (demande.id_compte,),
        ).fetchone()
        if compte is None:
            raise HTTPException(status_code=404, detail="Compte introuvable")

        reservation = connexion.execute(
            """
            INSERT INTO cles_idempotence
                (cle_idempotence, id_compte, montant_fcfa, statut)
            VALUES (%s, %s, %s, 'en_cours')
            ON CONFLICT (cle_idempotence) DO NOTHING
            RETURNING cle_idempotence
            """,
            (cle_idempotence, demande.id_compte, demande.montant_fcfa),
        ).fetchone()
        if reservation is None:
            resultat_existant = connexion.execute(
                """
                SELECT statut, reponse_json
                FROM cles_idempotence
                WHERE cle_idempotence = %s
                """,
                (cle_idempotence,),
            ).fetchone()
            if (
                resultat_existant is None
                or resultat_existant["reponse_json"] is None
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Résultat de transaction indisponible",
                )
            return reponse_transaction(
                resultat_existant["statut"], resultat_existant["reponse_json"]
            )

        motif_risque = verifier_risque_fraude(compte, demande.montant_fcfa)
        if motif_risque is not None:
            enregistrer_audit(connexion, demande, "refusee", motif_risque)
            contenu = {
                "reference_tx": demande.reference_tx,
                "decision": "refusee",
                "motif": motif_risque,
            }
            return enregistrer_resultat(
                connexion, cle_idempotence, "refusee_risque", contenu
            )

        if compte["solde_fcfa"] < demande.montant_fcfa:
            motif = "Solde insuffisant"
            enregistrer_audit(connexion, demande, "refusee", motif)
            contenu = {
                "reference_tx": demande.reference_tx,
                "decision": "refusee",
                "motif": motif,
            }
            return enregistrer_resultat(
                connexion, cle_idempotence, "refusee_solde", contenu
            )

        solde_restant = compte["solde_fcfa"] - demande.montant_fcfa
        connexion.execute(
            """
            UPDATE comptes
            SET solde_fcfa = %s, date_maj = CURRENT_TIMESTAMP
            WHERE id_compte = %s
            """,
            (solde_restant, demande.id_compte),
        )
        enregistrer_audit(connexion, demande, "acceptee")
        contenu = {
            "reference_tx": demande.reference_tx,
            "decision": "acceptee",
            "montant_fcfa": demande.montant_fcfa,
            "solde_restant_fcfa": solde_restant,
        }
        return enregistrer_resultat(connexion, cle_idempotence, "acceptee", contenu)


@app.get("/sante")
def verifier_sante() -> dict[str, str]:
    with ouvrir_connexion() as connexion:
        connexion.execute("SELECT 1")
    return {"etat": "ok", "base": "connectee"}