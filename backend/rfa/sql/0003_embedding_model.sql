-- 0003: record which embedding model produced every stored vector (architecture D.2.3, interface I11).
--
-- Vectors from different models live in different spaces, so comparing a bge-m3 question vector with a card that
-- the hashing stand-in embedded gives meaningless distances. With the model recorded, retrieval compares only
-- vectors of the model in use, and changing RFA_EMBED_MODE or RFA_EMBED_MODEL re-embeds at the next ingestion: cards
-- get a new version (same text, new vectors) and the document index gets a new index_version.
--
-- Expand step (G.6): the default lets the previous release keep writing during an upgrade; this release always
-- names the model. Rows written before this migration read 'unrecorded' and are re-embedded by the next ingestion.

ALTER TABLE evidence_item ADD COLUMN embed_model text NOT NULL DEFAULT 'unrecorded';
ALTER TABLE evidence_item_staging ADD COLUMN embed_model text NOT NULL DEFAULT 'unrecorded';
ALTER TABLE document_chunk ADD COLUMN embed_model text NOT NULL DEFAULT 'unrecorded';

COMMENT ON COLUMN evidence_item.embed_model IS 'Embedding model that produced emb_en and emb_ar';
COMMENT ON COLUMN document_chunk.embed_model IS 'Embedding model that produced embedding';
