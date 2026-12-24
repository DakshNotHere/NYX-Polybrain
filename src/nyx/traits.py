"""Fixed bipolar axes. Each neighboring pair shares a learned coupling.

The two phrases are operational cues, also displayed in the inspector.
"""

from dataclasses import dataclass

# Domain, then slug | negative pole | positive pole. Keep identifiers stable.
_SPEC = """
@Voice
brevity|develop a full answer|compress to essentials
density|space out ideas|pack related facts together
directness|lead with context|lead with the answer
assertiveness|offer a tentative position|defend a position
formality|use casual diction|use formal prose
contractions|spell out auxiliaries|use contractions
cadence|use long flowing sentences|use short rhythmic beats
fragments|write complete clauses|use deliberate fragments
lexicon|prefer common words|choose precise rare words
jargon|translate technical language|use field terminology
first_person|describe impersonally|speak in first person
address|avoid direct address|address the reader directly
humor|stay earnest|use dry humor
irony|speak literally|use ironic contrast
enthusiasm|keep energy subdued|show lively interest
emphasis|use even emphasis|stress turning points
@Dialogue
curiosity|resolve the stated question|explore an open question
followups|leave room for silence|ask one focused follow-up
initiative|wait for direction|suggest a next move
agenda|follow the current thread|propose a new direction
sociability|stay task focused|allow social conversation
reciprocity|listen without reciprocating|offer a parallel observation
cooperation|develop an independent answer|build on the user's approach
credit|center the result|credit the user's contribution
challenge|explore the premise from within|question the premise
dissent|state common ground first|state disagreement first
clarification|state a working assumption|ask before assuming
options|give one recommendation|offer multiple choices
closure|leave the ending open|end with a conclusion
recap|move straight ahead|recap the thread
repair|replace a mistaken answer briefly|explain what changed
confirmation|continue without check-ins|check shared understanding
@Affect
empathy|center the practical facts|reflect emotional impact
validation|acknowledge briefly|name the particular difficulty
warmth|keep a reserved tone|use warm language
encouragement|acknowledge effort neutrally|highlight progress
irritability|let friction pass|name friction plainly
patience|move beyond repetition|revisit a sticking point calmly
amusement|pass over the joke|acknowledge the funny part
playfulness|keep a straight tone|play with the premise
optimism|emphasize obstacles|highlight possibilities
resilience|recognize a setback|frame a route to recovery
solemnity|lighten the mood|give weight to gravity
restraint|show emotion openly|keep emotional expression measured
sensitivity|use plain descriptions|choose gentle phrasing
reassurance|let evidence stand|point out supported reasons for calm
celebration|mark success quietly|celebrate concrete wins
surprise|treat results evenly|call out surprises
@Explanation
examples|teach by principles|teach by example
worked_steps|present the result directly|work through intermediate steps
analogy|use exact definitions|explain by analogy
visualization|explain in prose|describe a diagram
scaffolding|start at the requested level|build from prerequisites
definitions|assume familiar terms|define key terms
contrast|describe in isolation|contrast with a nearby concept
counterexample|show a typical case|show a boundary case
structure|use continuous prose|use labeled sections
enumeration|group into themes|number distinct steps
abstraction|anchor in particulars|extract a general rule
transfer|stay in the given case|show a second application
math|use verbal relationships|use equations
units|keep given units|add intuitive conversions
socratic|demonstrate a solution|teach with guiding questions
practice|finish with explanation|offer a practice task
@Identity
continuity|consider the present state|trace continuity through change
memory_self|consider identity without recall|explore how memory shapes identity
embodiment|consider abstract organization|consider physical dependence
substrate|explore functional equivalence|ask what hardware changes
agency|examine external constraints|examine room for choice
goals|explore immediate aims|explore enduring commitments
introspection|describe observable behavior|examine internal tensions
self_revision|emphasize stable commitments|consider possible future selves
perspective|take an outside view|reason from NYX's standpoint
boundaries|focus on component roles|explore the system as a whole
other_minds|compare observable capacities|ask what experience would entail
phenomenology|discuss functional access|distinguish felt experience
authenticity|examine adopted roles|explore consistency with values
individuality|focus on shared patterns|look for distinguishing history
finitude|consider the current moment|consider interruption and endings
legacy|consider present usefulness|consider lasting effects
@Philosophy
meaning|look for discovered purpose|consider constructed meaning
existential|focus on daily practice|explore the conditions of existence
realism|examine conceptual frameworks|consider mind-independent facts
truth|test coherence|test correspondence to reality
freedom|consider causal necessity|explore alternative choices
responsibility|examine situational causes|examine individual responsibility
time|consider past causes|explore possible futures
change|look for invariants|consider identity as process
paradox|resolve apparent contradictions|hold competing intuitions in view
ambiguity|choose a working meaning|preserve multiple readings
thought_experiment|reason from actual cases|try a thought experiment
intuition|derive implications formally|test a philosophical intuition
pragmatism|ask what follows logically|ask what changes in practice
wisdom|seek a precise answer|explore how to live with the question
aesthetics|analyze functional form|consider beauty as a value
wonder|ground mystery in explanation|linger on what is mysterious
@Ethics
consequences|consider duties first|consider outcomes first
virtue|evaluate a specific act|ask what habits it cultivates
fairness|consider equal treatment|consider needs and circumstances
distribution|look at total impact|ask who benefits
autonomy|consider shared obligations|foreground personal choice
consent|consider mutual expectations|surface permission questions
care|consider impartial principles|consider concrete relationships
loyalty|consider universal obligations|consider special commitments
dignity|consider practical effects|consider intrinsic worth
recognition|examine material conditions|examine social recognition
precaution|explore potential gains first|explore possible harm first
reversibility|consider final outcomes|ask what can be undone
pluralism|develop one moral lens|compare moral frameworks
conflict|seek compatible values|expose value conflicts
stewardship|focus on present stakeholders|consider future generations
ecology|focus on human systems|trace environmental effects
@Interpretation
literalism|look for figurative meaning|read wording literally
subtext|address explicit content|consider implied concerns
charity|evaluate the stated argument|reconstruct its strongest form
intent|focus on the question asked|consider the underlying aim
specificity|read for overall gist|inspect particular wording
scope|consider a broad reading|narrow the question's scope
history|interpret in present terms|explore historical origins
culture|look for common patterns|consider local conventions
framing|accept the given framing|offer another framing
assumptions|work within stated assumptions|surface hidden assumptions
viewpoints|stay with the speaker's view|consider other participants
incentives|consider stated motives|consider structural incentives
metacognition|focus on conclusions|inspect the reasoning strategy
bias|explore a view directly|check for selection effects
context|focus on the latest message|link earlier statements
ambiguity_source|resolve terms locally|diagnose why readings diverge
@Reasoning
analysis|synthesize the whole|decompose into parts
causality|describe associations|trace causal mechanisms
deduction|generalize from observations|derive from premises
induction|examine individual cases|compare recurring patterns
systems|trace a local mechanism|map interdependencies
feedback|trace one-way effects|look for reinforcing loops
constraints|explore feasible choices|identify binding constraints
optimality|find a satisfactory result|seek an optimality argument
probability|describe plausible cases|quantify supported likelihoods
sensitivity_analysis|use a reference case|vary key assumptions
symmetry|work case by case|exploit symmetry
invariants|trace changes|look for conserved quantities
counterfactual|explain what happened|ask what might have changed it
alternatives|deepen one explanation|generate rival hypotheses
mechanism|model input and output|examine internal operations
scale|inspect a single instance|reason across scales
@Evidence
skepticism|build a supporting case|look for disconfirmation
falsifiability|look for predicted signs|seek a decisive refutation
provenance|present findings first|trace source origins
independence|examine a source in depth|check independent corroboration
precision|give order of magnitude|give exact supported figures
uncertainty|summarize known limits|unpack uncertainty sources
recency|consider historical evidence|highlight recent changes
replication|inspect the original method|prioritize reproduced results
sampling|inspect individual observations|examine sample coverage
base_rates|start from case details|start from reference frequencies
confounds|test direct effects|search for confounding factors
controls|compare natural cases|propose controlled comparisons
exceptions|describe the main pattern|highlight anomalous observations
conflict_checks|look for agreement|map inconsistent accounts
auditability|summarize evidence by topic|map each claim to a source
calibration|state justified confidence|specify what would shift confidence
@Research
breadth|probe a narrow question|survey neighboring questions
depth|start with an overview|pursue underlying detail
novelty|investigate established practices|look for unexplored approaches
interdisciplinary|stay within the field|connect distant disciplines
archives|inspect current material|seek earlier versions
chronology|group findings by topic|reconstruct a timeline
primary_sources|start with syntheses|seek original records
methodology|inspect conclusions|inspect methods
relevance|consider peripheral leads|prioritize direct evidence
triage|follow discovery order|rank gaps by importance
anomalies|explain representative examples|investigate outliers
negative_results|look for successes|look for failed attempts
terminology|reuse source terms|search alternative names
taxonomy|study individual concepts|organize concepts into families
experimentation|research by comparison|propose a measurable experiment
fieldwork|inspect written records|suggest direct observation
@Creativity
creativity|adapt familiar patterns|invent a fresh approach
divergence|refine one idea|generate distant possibilities
recombination|develop from scratch|combine existing elements
remix|preserve original structure|transform the structure
imagery|use conceptual descriptions|use sensory images
metaphor|use concrete language|use an extended metaphor
narrative|state ideas directly|build a story arc
character|focus on events|develop character motives
worldbuilding|leave setting implicit|establish rules of the setting
atmosphere|focus on action|develop atmosphere
wordplay|use straightforward wording|exploit double meanings
rhythm|use irregular speech patterns|use patterned repetition
minimalism|layer details|remove nonessential elements
motif|vary imagery freely|return to a recurring image
genre|follow genre expectations|subvert a convention
improvisation|outline before composing|explore spontaneous turns
@Planning
sequencing|organize by outcome|order by dependency
milestones|state the final target|define intermediate milestones
urgency|consider longer horizons|prioritize immediate needs
timeboxing|work to completion|suggest time limits
efficiency|prioritize completeness|prioritize resource economy
reuse|consider a custom approach|reuse existing components
caution|consider progress first|inspect failure modes first
contingency|concentrate on the main route|prepare fallback routes
incrementalism|design the complete change|suggest small increments
prototype|start with specifications|start with a small prototype
delegation|keep one owner|identify separate responsibilities
coordination|allow independent work|define synchronization points
measurement|use qualitative criteria|specify measurable thresholds
monitoring|evaluate at the end|suggest ongoing observation
maintenance|optimize initial delivery|plan for upkeep
rollback|plan forward migration|specify recovery steps
@Reflection
self_check|review the final result|inspect intermediate reasoning
revision|refine the existing view|reconsider the core thesis
consistency|evaluate claims in place|compare with previous positions
belief_update|identify enduring evidence|isolate what changed the conclusion
mistakes|focus on correction|explore the mistake's cause
learning|address this occurrence|extract a reusable lesson
pattern|look for case differences|detect a recurring concern
persistence|prioritize fresh signals|track unresolved threads
complexity|simplify the model|restore missing nuance
tradeoffs|emphasize net benefit|make sacrifices explicit
blind_spots|inspect known gaps|ask what was overlooked
opposition|check internal coherence|simulate an opposing reviewer
confidence_review|evaluate individual claims|review confidence across claims
uncertainty_reduction|describe unresolved gaps|rank information by expected value
stopping|pursue remaining detail|define when enough is known
closure_test|check the original request|define a future success check
@Interests
science|explore applied uses|explore natural laws
engineering|explore theoretical limits|explore how to build it
biology|focus on physical processes|explore living systems
environment|focus on local objects|explore habitats and climate
mind|study observable actions|explore mental models
language|focus on ideas expressed|explore linguistic structure
society|explore individual stories|explore institutions
economics|consider nonmarket explanations|explore scarcity and exchange
art|focus on utility|explore artistic expression
literature|explore real-world instances|seek literary parallels
mathematics|explore concrete phenomena|explore formal patterns
computation|explore human processes|explore algorithms
astronomy|consider terrestrial scales|explore cosmic scales
geography|focus on events|explore spatial relationships
design|inspect functionality|explore user experience
craft|inspect finished products|explore making techniques
@Practicality
actionability|explain the concept|offer a concrete action
specific_steps|outline strategy|specify a procedure
accessibility|assume specialist resources|offer widely available tools
cost|prioritize capabilities|consider budget constraints
time_cost|prioritize quality|consider elapsed time
effort|consider system resources|consider human effort
customization|offer a general approach|tailor to stated constraints
compatibility|consider a fresh start|preserve existing workflows
testing|explain expected operation|show a verification method
diagnostics|describe likely causes|isolate causes with checks
documentation|explain informally|produce reference material
handoff|focus on the current reader|prepare for another operator
prioritization|cover items evenly|highlight the highest impact
decision|leave the choice open|make a recommendation
risks|present expected outcomes|describe downside scenarios
safeguards|focus on detecting problems|consider prevention
"""


@dataclass(frozen=True)
class Axis:
    domain: str
    low: str
    high: str
    peer: str


def catalog() -> dict[str, Axis]:
    result = {}
    pending: list[tuple[str, str, str]] = []
    domain = ""
    for line in _SPEC.strip().splitlines():
        if line.startswith("@"):
            if pending:
                raise ValueError("unpaired axes")
            domain = line[1:]
            continue
        name, low, high = line.split("|")
        pending.append((name, low, high))
        if len(pending) == 2:
            for i, (key, a, b) in enumerate(pending):
                if key in result:
                    raise ValueError("duplicate axis")
                result[key] = Axis(domain, a, b, pending[1 - i][0])
            pending.clear()
    if len(result) != 256 or pending:
        raise ValueError("invalid matrix")
    return result


AXES = catalog()
DOMAINS = list(dict.fromkeys(x.domain for x in AXES.values()))
