import json
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DOSSIER_PROJET = Path(__file__).resolve().parent.parent
ADRESSE_API = "http://localhost:8000"
MONTANT_SCENARIO_1 = 1_000
MONTANT_SCENARIO_2 = 2_000
MONTANT_SCENARIO_3 = 1_000


def lire_solde(id_compte: int) -> int:
    requete_sql = (
        "SELECT solde_fcfa FROM comptes "
        f"WHERE id_compte = {id_compte};"
    )
    commande = [
        "docker",
        "compose",
        "exec",
        "-T",
        "base",
        "psql",
        "-U",
        "kamapay",
        "-d",
        "kamapay_demo",
        "-At",
        "-c",
        requete_sql,
    ]
    try:
        resultat = subprocess.run(
            commande,
            cwd=DOSSIER_PROJET,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except FileNotFoundError as erreur:
        raise RuntimeError(
            "Docker est introuvable. Démarrez PostgreSQL avec Docker Compose."
        ) from erreur
    except subprocess.TimeoutExpired as erreur:
        raise RuntimeError("La lecture du solde dans PostgreSQL a expiré.") from erreur

    if resultat.returncode != 0:
        detail = resultat.stderr.strip() or "erreur inconnue"
        raise RuntimeError(f"Impossible de lire le solde avec Docker Compose : {detail}")

    texte_solde = resultat.stdout.strip()
    if not texte_solde:
        raise RuntimeError(f"Le compte {id_compte} est introuvable dans PostgreSQL.")
    try:
        return int(texte_solde)
    except ValueError as erreur:
        raise RuntimeError(f"Solde illisible pour le compte {id_compte}.") from erreur


def envoyer_transaction(
    id_compte: int,
    montant_fcfa: int,
    reference_tx: str,
    cle_idempotence: str,
) -> tuple[int, dict[str, object]]:
    corps = json.dumps(
        {
            "id_compte": id_compte,
            "montant_fcfa": montant_fcfa,
            "reference_tx": reference_tx,
        }
    ).encode("utf-8")
    requete = Request(
        f"{ADRESSE_API}/transactions",
        data=corps,
        headers={
            "Content-Type": "application/json",
            "Idempotency-Key": cle_idempotence,
        },
        method="POST",
    )
    try:
        with urlopen(requete, timeout=10) as reponse:
            code_http = reponse.status
            texte = reponse.read().decode("utf-8")
    except HTTPError as erreur:
        code_http = erreur.code
        texte = erreur.read().decode("utf-8")
    except URLError as erreur:
        raise RuntimeError(f"Impossible de joindre l’API : {erreur.reason}") from erreur

    try:
        contenu = json.loads(texte)
    except json.JSONDecodeError as erreur:
        raise RuntimeError(f"La réponse de l’API n’est pas du JSON valide : {texte}") from erreur
    if not isinstance(contenu, dict):
        raise RuntimeError("La réponse de l’API n’a pas le format attendu.")
    return code_http, contenu


def verifier_sante() -> None:
    try:
        with urlopen(f"{ADRESSE_API}/sante", timeout=5) as reponse:
            contenu = json.loads(reponse.read().decode("utf-8"))
    except (HTTPError, URLError) as erreur:
        raise RuntimeError(f"L’API n’est pas joignable : {erreur}") from erreur
    if reponse.status != 200 or contenu.get("etat") != "ok":
        raise RuntimeError("L’API ou la connexion à la base n’est pas prête.")


def scenario_transaction_valide() -> None:
    id_compte = 1
    solde_avant = lire_solde(id_compte)
    if solde_avant < MONTANT_SCENARIO_1:
        raise AssertionError("Le compte 1 n’a pas assez de fonds pour ce scénario.")

    code_http, contenu = envoyer_transaction(
        id_compte,
        MONTANT_SCENARIO_1,
        f"SC1-{uuid.uuid4().hex}",
        f"cle-sc1-{uuid.uuid4().hex}",
    )
    solde_apres = lire_solde(id_compte)
    if code_http != 200 or contenu.get("decision") != "acceptee":
        raise AssertionError(f"La transaction valide a été refusée : {contenu}")
    if solde_apres != solde_avant - MONTANT_SCENARIO_1:
        raise AssertionError(
            f"Solde inattendu : avant={solde_avant}, après={solde_apres}."
        )

    print(
        "Scénario 1 : OK — transaction acceptée, "
        f"solde {solde_avant} → {solde_apres} FCFA."
    )


def scenario_cle_idempotence() -> None:
    id_compte = 2
    solde_avant = lire_solde(id_compte)
    if solde_avant < MONTANT_SCENARIO_2:
        raise AssertionError("Le compte 2 n’a pas assez de fonds pour ce scénario.")

    reference_tx = f"SC2-{uuid.uuid4().hex}"
    cle_idempotence = f"cle-sc2-{uuid.uuid4().hex}"
    reponses = [
        envoyer_transaction(
            id_compte, MONTANT_SCENARIO_2, reference_tx, cle_idempotence
        )
        for _ in range(3)
    ]
    solde_apres = lire_solde(id_compte)

    if any(code_http != 200 for code_http, _ in reponses):
        raise AssertionError(f"Une relance a échoué : {reponses}")
    if not all(contenu == reponses[0][1] for _, contenu in reponses):
        raise AssertionError("Les trois réponses ne sont pas identiques.")
    if reponses[0][1].get("decision") != "acceptee":
        raise AssertionError(f"La transaction répétée n’a pas été acceptée : {reponses[0][1]}")
    if solde_apres != solde_avant - MONTANT_SCENARIO_2:
        raise AssertionError(
            f"Le compte a été débité plusieurs fois : avant={solde_avant}, "
            f"après={solde_apres}."
        )

    print(
        "Scénario 2 : OK — 3 envois, même réponse, un seul débit "
        f"de {MONTANT_SCENARIO_2} FCFA."
    )


def scenario_transaction_bloquee() -> None:
    id_compte = 3
    solde_avant = lire_solde(id_compte)
    code_http, contenu = envoyer_transaction(
        id_compte,
        MONTANT_SCENARIO_3,
        f"SC3-{uuid.uuid4().hex}",
        f"cle-sc3-{uuid.uuid4().hex}",
    )
    solde_apres = lire_solde(id_compte)

    if code_http != 403 or contenu.get("decision") != "refusee":
        raise AssertionError(f"La transaction à risque n’a pas été refusée : {contenu}")
    if solde_apres != solde_avant:
        raise AssertionError(
            f"Le solde du compte à risque a changé : avant={solde_avant}, "
            f"après={solde_apres}."
        )

    print(
        "Scénario 3 : OK — changement de SIM détecté, transaction refusée, "
        f"solde inchangé à {solde_apres} FCFA."
    )


def main() -> int:
    print("Vérification de l’API et de la base...")
    try:
        verifier_sante()
        scenario_transaction_valide()
        scenario_cle_idempotence()
        scenario_transaction_bloquee()
    except (AssertionError, RuntimeError) as erreur:
        print(f"ÉCHEC — {erreur}", file=sys.stderr)
        return 1

    print("Tous les scénarios sont réussis.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())