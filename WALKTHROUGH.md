# Walkthrough: check I understand it

Answer these without looking at the code. Then check against the code and the running demo.

1. In the "Inverted index" box, type `PAN, Steel-prestige` and click "Analyze phrase". Then replace it with `prestige pans` and click again. For each phrase, which tokens appear, which posting list does each token have, and what does "Matching doc IDs" show? Explain each difference between what you typed and what the panel worked with.
2. On the Search tab, with every filter empty, pick "Fuzzy" and search `HQ`, then `Soyn`. Each is one slip from a brand the generator uses (HP, Sony). Does each search find products of that brand? Work it out field by field.
3. Set "Batch size" to 500, click "Start", then click "Pause" while the run is going. With the status at "paused" and the amber note about the shard count on screen, change "Primary shards" from 3 to 5. Which of "Start", "Pause" and "Resume" can you click? If you click "Start", what happens to the Indexed tile, to the documents already written and to the shard list on the Cluster tab, and how does that fit with what the note says?
