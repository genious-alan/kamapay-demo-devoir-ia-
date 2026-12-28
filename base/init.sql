-- Comptes de démonstration utilisés par KamaPay.
CREATE TABLE comptes (
    id_compte SERIAL PRIMARY KEY,
    titulaire TEXT NOT NULL,
    solde_fcfa BIGINT NOT NULL DEFAULT 0,
    changement_sim_recent BOOLEAN NOT NULL DEFAULT FALSE,
    date_maj TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Clés conservées pour éviter de traiter deux fois une même demande.
CREATE TABLE cles_idempotence (
    cle_idempotence TEXT PRIMARY KEY,
    id_compte INTEGER NOT NULL REFERENCES comptes (id_compte),
    montant_fcfa BIGINT NOT NULL,
    statut TEXT NOT NULL,
    reponse_json JSONB,
    date_creation TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Historique des décisions prises sur les transactions.
CREATE TABLE journal_audit (
    id BIGSERIAL PRIMARY KEY,
    reference_tx TEXT NOT NULL,
    id_compte INTEGER NOT NULL REFERENCES comptes (id_compte),
    montant_fcfa BIGINT NOT NULL,
    decision TEXT NOT NULL,
    motif TEXT,
    date_creation TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO comptes (titulaire, solde_fcfa, changement_sim_recent) VALUES
    ('Aminata Diallo', 150000, FALSE),
    ('Boubacar Traoré', 85000, FALSE),
    ('Fatou Ndiaye', 42000, TRUE);