# Paraphrase evaluation v2: revised DRAFT, revision 3 (2026-11-24) - NOT FROZEN

Status: question list revised after the user's reviews. Q25, Q27 and Q33 use the user's wording; Q15 was reworded and approved; Q23 was REPLACED in this revision (user decision 2026-11-24). Draft gold labels (rendered-page verified, see `plans/milestone-6-paraphrase-v2-gold-draft.md`) are NOT frozen and NOT hashed. Nothing committed, no retrieval run on these questions. Waiting for the user's final approval. Frozen 24-question benchmark untouched (questions.json SHA-256 feace3df3d88d8dc... re-checked, git working tree clean). No code, configuration, index, embedding or backup changed; MiniLM unchanged; no Gemini calls; no pushes; Phase 5 not started.

## Potential evaluation bias (documented as required)
The draft questions (all except Q25, Q27 and Q33, which the user wrote, and Q23, which the user supplied in revision 3) were drafted by the assistant AFTER it had reviewed the earlier retrieval failures (V1-V4, D1, P3 of the frozen set). The assistant therefore knew which kinds of wording had failed, which may make this set easier or harder for certain retrievers than a neutral sample of real student questions. Topics were taken from the textbook's own chapter section lists, and no retrieval output was used to pick or word questions. Mitigations: four questions written by the user, a sealed test set, blind gold labels from the book, a second annotation, and the pre-registered adoption rule. This risk is not eliminated.

## Structure
40 questions: 10 development (dev) and 30 sealed test (test). All 16 chapters represented; every chapter has at least 2 questions overall and at least 1 in the sealed test. 10 student-style (SS) questions: 3 dev (Q03, Q23, Q39), 7 test. Style codes: C concept described without the term, I informal, S synonym/terminology mismatch, T task phrasing, N notation inside the question, SS student-style.

| ID | Ch | Split | Style | Question |
|---|---|---|---|---|
| Q01 | 1 | test | C | Comment rendre continue en un point une fonction qui n'y est pas définie ? |
| Q02 | 1 | test | C | Que dire de la limite d'une fonction coincée entre deux autres fonctions qui ont la même limite ? |
| Q03 | 1 | dev | SS | comment on montre qu'une fonction est continue en un point ? je comprends pas la limite a gauche et a droite |
| Q04 | 2 | test | S | Comment trouver le point où la courbe d'une fonction change de concavité ? |
| Q05 | 2 | test | SS | comment on derive sin(2x+1) ? et (3x²-1)^5 ? je melange tout |
| Q06 | 2 | dev | S | Comment majorer l'écart entre f(a) et f(b) quand on connaît une borne de la dérivée ? |
| Q07 | 3 | test | S | Une fonction qui ne fait que monter a-t-elle une fonction inverse ? |
| Q08 | 3 | test | C | Comment obtenir la courbe de la fonction réciproque à partir de celle de f ? |
| Q09 | 4 | test | T (replaces old Q09) | Comment obtenir la courbe de f(x)+k et celle de -f(x) à partir de la courbe de f ? |
| Q10 | 4 | dev | T | Comment montrer qu'un point est centre de symétrie de la courbe d'une fonction ? |
| Q11 | 5 | test | S | Comment retrouver une fonction quand on connaît sa dérivée ? |
| Q12 | 5 | test | SS | cest quoi une primitive de 1/x et de cos(2x) svp |
| Q13 | 6 | test | N | dérivée de ln(x²+1) et primitive de u'/u |
| Q14 | 6 | test | I | pourquoi le log d'un produit devient une somme ? |
| Q15 | 6 | dev | C (revised) | Comment s'appelle la fonction définie sur les réels strictement positifs qui transforme un produit en somme ? |
| Q16 | 7 | test | S | Quelle est la fonction qui est égale à sa propre dérivée ? |
| Q17 | 7 | test | N | dérivée de e^(2x+1) et primitive de x e^(x²) |
| Q18 | 7 | dev | S | Comment définir 2^x quand x n'est pas un entier ? |
| Q19 | 8 | test | C | Comment calculer l'aire sous une courbe entre deux valeurs de x ? |
| Q20 | 8 | test | SS | cest quoi la formule de la valeur moyenne d'une fonction sur [a,b] |
| Q21 | 8 | test | S | Comment calculer le volume d'un solide obtenu en faisant tourner une courbe autour de l'axe des abscisses ? |
| Q22 | 9 | test | C | Comment montrer qu'une suite se rapproche d'un nombre sans calculer directement sa limite ? |
| Q23 | 9 | dev | SS (user, replaces old Q23) | comment on montre qu'une suite est croissante ou decroissante ? je sais jamais quelle methode prendre |
| Q24 | 10 | test | C | Comment mesurer la distance entre l'origine et le point qui représente un nombre complexe ? |
| Q25 | 10 | test | SS (user) | comment je peux écrire un nombre complexe sous forme exponentielle ? je sais pas comment trouver le module et l'argument |
| Q26 | 10 | test | T | Comment savoir si deux vecteurs du plan sont perpendiculaires avec les nombres complexes ? |
| Q27 | 11 | dev | T (user) | Comment résoudre une équation du second degré dans C quand son discriminant est négatif ? |
| Q28 | 11 | test | S | Comment trouver tous les nombres dont le cube vaut 1 ? |
| Q29 | 12 | test | SS | comment savoir si 2 droites dans l'espace se coupent ou pas ?? |
| Q30 | 12 | test | S | Comment trouver l'équation d'un plan connaissant un point et un vecteur perpendiculaire à ce plan ? |
| Q31 | 13 | test | C | Quel calcul donne un vecteur perpendiculaire à deux vecteurs de l'espace ? |
| Q32 | 13 | dev | T | Comment calculer le volume d'un tétraèdre avec des vecteurs ? |
| Q33 | 13 | test | SS (user) | si on me donne le centre et un point d'une sphere, comment je trouve son equation ? |
| Q34 | 14 | dev | I | comment calculer la proba d'un événement sachant qu'un autre est déjà arrivé ? |
| Q35 | 14 | test | S | Deux événements sans influence l'un sur l'autre : comment le vérifier par le calcul ? |
| Q36 | 14 | test | SS | cest quoi la formule de bayes et quand on l'utilise |
| Q37 | 15 | test | C | Quelle loi décrit un temps d'attente avant une panne, quand l'appareil ne vieillit pas ? |
| Q38 | 15 | test | N | E(X) et V(X) pour une loi B(n,p) |
| Q39 | 16 | dev | SS | on me demande un ajustement affine mais jai pas compris comment placer G1 et G2 |
| Q40 | 16 | test | S | Comment mesurer si deux variables sont liées linéairement dans une série statistique ? |

Dev (10): Q03, Q06, Q10, Q15, Q18, Q23, Q27, Q32, Q34, Q39. Sealed test (30): all others. Student-style: Q03, Q23, Q39 (dev); Q05, Q12, Q20, Q25, Q29, Q33, Q36 (test).
Old Q09 ("Comment trouver les asymptotes de la courbe d'une fonction rationnelle ?") is withdrawn and replaced (assistant's decision under the user's delegation, 2026-11-24) because its primary pages lay in ch1 so ch4 had no sealed question answered by ch4 content; the new Q09 is answered on p82 (ch4). Old Q09 is not part of the dataset and not labelled.
Old Q23 ("pour prouver une propriete vraie pour tout n on fait comment ? je narrive pas la redaction") is withdrawn: the textbook never states the principle of induction, so no page could be its primary label. It is kept here only as a record and is NOT part of the dataset and NOT labelled anywhere else.
Q15 revision reason: "vaut 0 en 1" follows from f(ab)=f(a)+f(b), so it added no information; the revised wording asks for the name of the function, is clearly about the logarithm and does not name it.
Q34 vs Q36: different concepts and different primary pages (p315 vs p321); residual risk recorded in the gold draft.
Overlap with the frozen 24 (different wording, separate labels): Q15 (D2), Q24 (D4), Q35 (P4), Q39 and Q40 (V4, F4), and the new Q23 with E4 ("étudier une suite définie par une relation de récurrence"), same chapter and nearby pages but a different question (monotonicity methods vs convergence of u(n+1)=f(u(n))).

## Gold labelling, dataset freeze and discipline
Blind labels from the textbook, verified on rendered pages (see gold draft). No retrieval before the freeze; SHA-256 of separate dev and test files only after the user's final approval; local commit only after that. Second annotation: a mathematics teacher is preferred; if none can be arranged the project owner does the blind pass (blank sheet in `plans/milestone-6-paraphrase-v2-annotator-sheet.md`, 10 questions: 5 dev, 5 test). No Claude-generated annotation will be used as a substitute. Disagreements are recorded explicitly, never forced. Dev-only diagnostics (candidate pools, RRF settings, chapter header, duplicate-page crowding, hyphenation, French adequacy of MiniLM) on temporary copies; at most two candidates shortlisted before any sealed run; sealed test only after candidates are declared; frozen 24 only as the final no-harm check; 15-point rule as a practical criterion, not statistical proof; separate, clearly marked post-hoc V3/V4 sensitivity analysis that never overwrites the original labels.
