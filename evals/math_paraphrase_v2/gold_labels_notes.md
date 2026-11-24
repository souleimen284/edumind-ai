# Paraphrase v2: DRAFT gold labels, revision 4 (all primary pages rendered), NOT FROZEN, NOT HASHED (2026-11-24)

First annotator = Claude. Labels come from the textbook only. No retrieval output, index, chunk file, structure file or earlier evaluation result was used, and no retrieval has been run on the 40 questions. Pages are physical PDF pages (same numbering as the indexes' page_number).

## Method and status
Every primary page was rendered from the PDF (100 dpi) and read as an image; the statement that answers the question was seen on the page. Supporting pages marked "text-read" were not rendered (extracted text only) and no primary label depends on them. Definitions. Primary = a page that states the definition, theorem, formula or method asked for. Supporting = activity, solved example, course summary. Exercise statements without solution are never labelled. Confidence H = answering statement seen on the rendered primary page.
Flag column: T = the textbook's terminology differs from the question's wording; C = the textbook's coverage is partial or indirect for this question (reported as a limitation, label kept). Flags describe the question-book gap; they do not change the labels.
Revision 4 change: Q09 replaced (see table). Revision 3 changes: old Q23 withdrawn and replaced by the user's question (new Q23 labelled from scratch, old label not carried over); Q16 primary page p148 rendered and confirmed.

## Gold labels (40 questions)
| ID | Split | Chapters | Primary | Supporting | Conf | Flag | What the primary page shows / note |
|---|---|---|---|---|---|---|---|
| Q01 | test | 1 | 11 | 27 | H | | Definition of the prolongement par continuité (p11 box); résumé p27 |
| Q02 | test | 1 | 13 | 14, 27 | H | T | Théorème: g<=f<=h with the same limit gives the limit (p13); other comparison theorems p14. The book never says "gendarmes" or "coincée" |
| Q03 | dev | 1 | 10 | 19 | H | C | Box "Théorèmes" p10: continuity at x0 iff lim f = f(x0); continuous at x0 iff continuous on the right and on the left. No further explanation of left/right limits in the course body. p19 is continuity on intervals |
| Q04 | test | 2 | 44 | 43, 45, 53 | H | T | Point d'inflexion (curve crosses its tangent) and theorem: f'' vanishing and changing sign gives an inflexion point (p44). The word "concavité" does not appear on these pages; p45 box is the f'-stationary case |
| Q05 | test | 2 | 42, 43, 49 | 53 | H | | Usual derivatives incl. sin(ax+b) (p42); f^n rule (p43); composition (g∘f)'=(g'∘f)f' (p49). Two parts, three pages |
| Q06 | dev | 2 | 51 | 50, 53 | H | | Inégalités des accroissements finis m(b-a)<=f(b)-f(a)<=M(b-a) and corollary |f(b)-f(a)|<=k|b-a| (p51); TAF p50 |
| Q07 | test | 3 | 65 | 67, 71 (text-read) | H | C | Theorem: f strictly monotone on I gives a bijection of I onto f(I) with a réciproque (p65). Continuity is needed for the inverse's continuity, not for existence; the question does not mention it |
| Q08 | test | 3 | 65 | 67, 71 (text-read) | H | | Item 5 of the theorem box: curves of f and f^-1 symmetric about y = x (p65) |
| Q09 | test | 4 | 82 | 90 | H | T | NEW question (replaces the withdrawn asymptote question; old label not carried over). Box p82 (rendered): for g(x)=f(x)+k the curve is the image of the curve of f by the translation of vector k·j; for h(x)=-f(x) the curve is the image of C by the axial symmetry of axis (O,i). Terminology: the book says "translation" and "symétrie axiale" (the question does not). p90 résumé only mentions "transformations planes" generically; the p82 activity statements (items 5-6) give no solution |
| Q10 | dev | 4 | 80, 90 | 84 | H | | Criterion for a centre of symmetry W(a,b): f(2a-x)=2b-f(x), 2a-x in D (box p80, résumé p90); p84 activity statements |
| Q11 | test | 5 | 101, 102 | 109 (text-read) | H | | Definition of a primitive (p101); all primitives are F + c (Théorème 2, p102); uniqueness with F(a)=b (Théorème 3, p102) |
| Q12 | test | 5, 6 | 104, 119 | 126, 133 | H | C | Primitive of cos(ax+b) is (1/a) sin(ax+b) (table p104); ln defined as the primitive of 1/x on ]0,+inf[ vanishing at 1 (p119 box). Over R* the form ln|x| comes from the u'/u box (p126, résumé p133). Two parts, two chapters |
| Q13 | test | 6 | 126 | 133 | H | | (ln u)' = u'/u theorem and "Retenons" box on primitives of u'/u, both on p126; résumé p133 |
| Q14 | test | 6 | 120 | 121 | H | | Propriété fondamentale ln(ab)=ln a + ln b (p120 box); p121 properties for quotient, inverse, powers |
| Q15 | dev | 6 | 119, 120 | 121 | H | | Revised wording. ln defined p119 (box); product-to-sum property p120 (box) |
| Q16 | test | 7 | 148 | 157 | H | | "Retenons" box: exp is differentiable on R and exp'(x)=exp(x)=e^x (p148, rendered and confirmed); résumé p157 (rendered) |
| Q17 | test | 7 | 151, 152 | 158 (text-read) | H | | (e^u)' = u' e^u ("Retenons", p151); primitives of u' e^u are e^u + k ("Retenons", p152). One half of the question on each page |
| Q18 | dev | 7 | 152 | 153 | H | | Definition box: for a > 0, a^x = e^(x ln a) for all real x (p152); p153 holds activity statements on the laws of a^x and the definition of x^r |
| Q19 | test | 8 | 180 | 182, 185 | H | | Box "Interprétation géométrique de l'intégrale": area under the curve = integral of f (f>=0), integral of |f| in general (p180); area between two curves p182; résumé p185 |
| Q20 | test | 8 | 176 | 177, 184 (text-read) | H | | Théorème de la moyenne box: the real 1/(b-a) times the integral of f is the valeur moyenne (p176) |
| Q21 | test | 8 | 183 | 185 | H | | Théorème admis: V = pi times the integral of f^2 for a rotation about the x axis (p183 box); résumé p185 |
| Q22 | test | 9 | 203 | 205, 211 | H | | Théorème admis: decreasing and bounded below, or increasing and bounded above, implies convergent (p203 box); solved example p205; résumé p211 |
| Q23 | dev | 9 | 198 | 197, 199, 210 | H | C | NEW question (replaces the withdrawn induction question). Box "Techniques d'étude de la monotonie d'une suite" (p198, rendered): to study monotonicity use one of (1) the sign of u(n+1)-u(n), (2) a proof by induction, (3) compare u(n+1)/u(n) to 1 when all terms are non-zero and of the same sign, with the rules "ratio >= 1 gives increasing, ratio <= 1 gives decreasing" for strictly positive terms. This gives the choice of methods and the conditions of the third one. Coverage limit: the book does not give a rule for picking among methods beyond those conditions; p199 (solved exercise) shows the difference method on n²/3^n and on a sum, and the ratio method on e^-n, which illustrates the choice. p197 defines increasing/decreasing; p210 repeats the box in the résumé. The p198 activities (4-6) are statements without solutions |
| Q24 | test | 10 | 225 | 233 (text-read) | H | | Definition of the module and |z| = OM (p225 boxes) |
| Q25 | test | 10 | 225, 228, 229 | 234, 235 | H | | Module (p225); r, theta, a = r cos(theta), b = r sin(theta) and the trigonometric form (p228); e^(i theta) = cos + i sin and z = r e^(i theta) (p229); résumé p234 (r = sqrt(a²+b²), cos = a/r, sin = b/r), p235. Three-part question |
| Q26 | test | 10 | 232 | 231, 235 | H | | Box p232: u and v colinear iff z/z' real; orthogonal iff z/z' purely imaginary. p231 real/imaginary criteria through arg z; résumé p235 |
| Q27 | dev | 11 | 245, 246 | 250 (text-read) | H | | Revised wording. General solutions with lambda a square root of the discriminant (p245 box); Delta<0 with real coefficients: conjugate solutions (-b ± i sqrt(-Delta))/2a (p246 box) |
| Q28 | test | 11 | 247 | 248, 250 (text-read) | H | T, C | Theorem: z^n = Z has n solutions r^(1/n) e^(i(theta+2k pi)/n) (p247 box); with Z = 1 this gives the cube roots. The cube roots of unity appear only in an activity statement (p248). The book says "racines cubiques de l'unité" |
| Q29 | test | 12 | 262 | 269 (text-read) | H | | Table of the relative positions of two lines (parallel, coincident, secant, not coplanar) with vector and intersection criteria |
| Q30 | test | 12, 13 | 280 | 296 (text-read) | H | C | Box: the plane through A with normal N is the set of M with AM . N = 0; box: (a,b,c) is a normal vector of ax+by+cz+d=0. The plane topic starts in ch12, the normal-vector box is in ch13 |
| Q31 | test | 13 | 283 | 296, 297 (text-read) | H | | Definition of the produit vectoriel: w is normal to the plane (ABC) (p283 box) |
| Q32 | dev | 13 | 298 | 288, 289 | H | C | Résumé: volume of a tetrahedron = (1/6)|(AB,AC,AD)| (p298). p289 contains the same formula only as a "show that" statement; p288 defines the produit mixte |
| Q33 | test | 13 | 292 | 293, 298 | H | C | Box: sphere of centre I(a,b,c) and radius R has equation (x-a)²+(y-b)²+(z-c)²=R² (p292). The book never states that R = IA when a point of the sphere is given (activity p293 handles a diameter) |
| Q34 | dev | 14 | 315 | 314, 324 | H | | Definition of p(A/B) = p(A∩B)/p(B) (p315 box); p314 introductory activity; résumé p324 |
| Q35 | test | 14 | 316 | 324 | H | | Definition: A and B independent iff p(A∩B)=p(A)p(B) (p316 box) |
| Q36 | test | 14 | 321 | 324 | H | | Principe des probabilités totales and Formule de Bayes (p321 boxes); résumé p324 |
| Q37 | test | 15 | 351, 352 | 356 | H | T | Definition and "durée de vie" example of the loi exponentielle (p351); box with p(X>s+t / X>s)=p(X>t)=e^(-lambda t) (p352). The words "ne vieillit pas" do not appear; the match is the absence-of-memory property |
| Q38 | test | 15 | 343 | 354 (text-read) | H | | Loi binomiale box: E(X)=np, V(X)=np(1-p) (p343) |
| Q39 | dev | 16 | 373, 374 | 383 | H | | Méthode de Mayer: split the cloud, points moyens G1, G2, droite (G1G2) passing through G (box starting p373, continued p374); résumé p383 |
| Q40 | test | 16 | 376, 377 | 383 | H | | Definition of the coefficient de corrélation linéaire (p376 box); interpretation for |r| close to 1 (p377 commentaires); résumé p383 |

## Ambiguities and limits (nothing forced)
1. No unresolved question remains: every question has a primary page whose rendered content answers it. Q23's previous unresolved item no longer applies because that question was withdrawn.
2. Questions with a recorded terminology or coverage gap (flags): Q02, Q03, Q04, Q07, Q09 (T), Q12, Q23, Q28, Q30, Q32, Q33, Q37.
3. Q34 vs Q36: different primary pages; the Bayes page uses conditional-probability notation, so a retriever returning p321 for Q34 counts as a miss.
4. New Q23 and frozen E4 share the topic area (sequences, pages around 198-205); labels are separate and the questions differ.
5. Supporting pages marked text-read were not rendered; they do not affect primary-page metrics.
6. Consistency check (script, all three drafts): IDs Q01-Q40 present once in each file; development/test split is 10/30 and identical in the question list and the labels; the 10 sheet questions match the question list word for word and carry no labels; the withdrawn Q23 text appears in no label file or sheet; every question's assigned chapter appears in its gold chapter list; no page is both primary and supporting. One question has its primary page outside its assigned chapter: Q30 (assigned ch12, primary p280 is in ch13); chapter-level hit for Q30 should use the gold chapter list (12, 13). The earlier Q09 mismatch (asymptotes, ch1 pages) was removed by replacing Q09 with a question answered on p82 (ch4); every chapter now has at least one sealed-test question whose primary page lies in that chapter (checked by script).
7. These labels are the first annotator's alone until a second annotation is done. Nothing is frozen or hashed.
