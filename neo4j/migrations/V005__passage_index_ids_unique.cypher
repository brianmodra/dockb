// The passage index looks its nodes up by id while it writes them. Without a
// constraint, each lookup scans every node with the label.
CREATE CONSTRAINT passage_id_unique IF NOT EXISTS FOR (n:Passage) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT passage_detail_id_unique IF NOT EXISTS FOR (n:PassageDetail) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT paragraph_embedding_id_unique IF NOT EXISTS FOR (n:ParagraphEmbedding) REQUIRE n.id IS UNIQUE;
