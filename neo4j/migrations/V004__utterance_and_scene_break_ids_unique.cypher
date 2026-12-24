// Both ids are used in MERGE. Without a constraint, each MERGE scans every node with
// the label, and two at the same moment can each create the node.
//
// A database that already holds two nodes with one id refuses these constraints.
// neo4j/repair_duplicate_utterances_and_scene_breaks.cypher removes the extra ones.
CREATE CONSTRAINT utterance_id_unique IF NOT EXISTS FOR (u:Utterance) REQUIRE u.id IS UNIQUE;
CREATE CONSTRAINT scene_break_id_unique IF NOT EXISTS FOR (sb:SceneBreak) REQUIRE sb.id IS UNIQUE;

// The (owner, title_key) constraint does not serve a query that filters on `owner` alone.
CREATE INDEX document_owner IF NOT EXISTS FOR (d:Document) ON (d.owner);
