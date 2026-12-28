# KamaPay

## Le projet

C’est un petit labo pour un devoir. Il sert à montrer l’anti-double débit avec
une clé d’idempotence, le refus d’un solde négatif, un contrôle antifraude avant
le débit et l’écriture d’un journal d’audit.

Ce n’est pas la vraie production de KamaPay. Les comptes et les mots de passe
sont juste des données de démonstration.

## Démarrer

Depuis le dossier du projet :

```bash
docker compose up --build -d
docker compose ps
```

Vérifier que l’API répond :

```bash
curl http://localhost:8000/sante
```

## Lancer les scénarios

```bash
python3 tests/lancer_scenarios.py
```

Le script vérifie les soldes dans PostgreSQL avec `docker compose exec`.
Sous Ubuntu, si Docker indique une erreur de permission, relance les commandes
Docker avec `sudo`. Pour le script, on peut faire :

```bash
sudo python3 tests/lancer_scenarios.py
```

## Vérifier les données

Afficher les comptes et leurs soldes :

```bash
docker compose exec -T base psql -U kamapay -d kamapay_demo \
  -c "SELECT id_compte, titulaire, solde_fcfa, changement_sim_recent FROM comptes ORDER BY id_compte;"
```

Voir les clés d’idempotence et leurs réponses :

```bash
docker compose exec -T base psql -U kamapay -d kamapay_demo \
  -c "SELECT cle_idempotence, id_compte, statut, reponse_json FROM cles_idempotence ORDER BY date_creation DESC LIMIT 10;"
```

Voir les dernières lignes d’audit :

```bash
docker compose exec -T base psql -U kamapay -d kamapay_demo \
  -c "SELECT reference_tx, id_compte, montant_fcfa, decision, motif FROM journal_audit ORDER BY date_creation DESC LIMIT 10;"
```

Si la commande `docker compose exec` est refusée par Ubuntu, ajoute `sudo`
devant `docker`.