// Data repair to run BEFORE `make migrate` when V004 is refused because two
// utterances, or two scene breaks, have the same id.
//
// Of the utterances with one id, the one whose speaker the writer corrected by hand is
// kept, because the correction cannot be worked out again from the text.
//
// Safe to run repeatedly: it touches only nodes that share their id with another.
MATCH (u:Utterance)
WHERE u.id IS NOT NULL
WITH u, COUNT { (u)-[:SPOKEN_BY {method: 'manual'}]->() } AS corrections
ORDER BY corrections DESC
WITH u.id AS id, collect(u) AS copies
UNWIND copies[1..] AS extra
DETACH DELETE extra;

MATCH (sb:SceneBreak)
WHERE sb.id IS NOT NULL
WITH sb.id AS id, collect(sb) AS copies
UNWIND copies[1..] AS extra
DETACH DELETE extra;
