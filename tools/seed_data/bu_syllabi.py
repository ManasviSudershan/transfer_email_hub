"""Synthetic BU syllabi (one PDF per BU catalog course) for the simulated BU syllabus store (bu_syllabi table, task 1.10).

These are PLACEHOLDERS for demonstration: the topics are generic descriptions written from each course's code and title, not real BU syllabi.
Every PDF says so on its first page. Files are named like CAS_CS_111_Syllabus.pdf, the form BuSyllabusLoader expects.

    python -m tools.seed_data.bu_syllabi [--out DIR]       (default data/synthetic/syllabi)
"""
from __future__ import annotations

import argparse
import os

from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Spacer

from ._pdf import P

TERM = "Fall 2025"
CREDITS = "4"

# code -> (title, description, topics). Titles and credits match the catalog loaded from the workbook.
COURSES: dict[str, tuple[str, str, list[str]]] = {
    "CAS BI 107": ("Biology 1", "An introduction to the molecular and cellular basis of life, for science majors.",
                   ["Chemistry of life: water, macromolecules", "Cell structure and organelles", "Membranes and transport", "Enzymes and metabolism",
                    "Cellular respiration and photosynthesis", "DNA structure and replication", "Gene expression: transcription and translation", "Cell cycle and mitosis"]),
    "CAS BI 108": ("Biology 2", "A survey of organismal biology: evolution, diversity, physiology and ecology.",
                   ["Mendelian genetics and inheritance", "Natural selection and evolution", "Speciation and phylogeny", "Diversity of microbes, plants and animals",
                    "Plant structure and function", "Animal physiology and homeostasis", "Population and community ecology", "Ecosystems and conservation"]),
    "CAS BI 203": ("Cell Biology", "The structure and function of eukaryotic cells, with attention to experimental methods.",
                   ["Membrane structure and dynamics", "Protein sorting and the secretory pathway", "Cytoskeleton and motor proteins", "Cell signaling pathways",
                    "Cell cycle control and checkpoints", "Apoptosis and cancer", "Microscopy and imaging methods", "Cell adhesion and the extracellular matrix"]),
    "CAS BI 206": ("Genetics", "Classical, molecular and population genetics, including problem solving and data analysis.",
                   ["Mendelian and extended inheritance patterns", "Linkage and gene mapping", "Chromosome structure and mutation", "Bacterial and viral genetics",
                    "Regulation of gene expression", "Recombinant DNA and genomics", "Population genetics and Hardy-Weinberg", "Quantitative traits and heritability"]),
    "CAS CH 101": ("General Chemistry 1", "The first semester of general chemistry: atoms, bonding, stoichiometry and the behavior of gases.",
                   ["Measurement, atoms and the periodic table", "Stoichiometry and the mole", "Chemical reactions in solution", "Gases and the gas laws",
                    "Thermochemistry and enthalpy", "Atomic structure and quantum numbers", "Periodic trends", "Chemical bonding and Lewis structures"]),
    "CAS CH 102": ("General Chemistry 2", "The second semester of general chemistry: equilibrium, kinetics, acids and bases, and electrochemistry.",
                   ["Intermolecular forces and liquids", "Solutions and colligative properties", "Chemical kinetics and rate laws", "Chemical equilibrium",
                    "Acids, bases and pH", "Buffers and titrations", "Thermodynamics: entropy and free energy", "Electrochemistry"]),
    "CAS CH 203": ("Organic Chemistry 1", "Structure, bonding and reactivity of organic molecules, with an emphasis on mechanisms.",
                   ["Structure, bonding and functional groups", "Stereochemistry and chirality", "Alkanes and conformational analysis", "Alkenes and addition reactions",
                    "Substitution and elimination mechanisms", "Alkynes", "Alcohols and ethers", "Infrared and NMR spectroscopy"]),
    "CAS CH 204": ("Organic Chemistry 2", "Carbonyl chemistry, aromatic compounds and the synthesis of multi-step organic targets.",
                   ["Aromaticity and electrophilic aromatic substitution", "Aldehydes and ketones", "Carboxylic acids and derivatives", "Enolates and condensation reactions",
                    "Amines", "Carbohydrates", "Amino acids and peptides", "Multi-step synthesis and retrosynthesis"]),
    "CAS CS 111": ("Introduction to Computer Science 1", "A first course in programming and computational problem solving for majors.",
                   ["Variables, types and expressions", "Conditionals and boolean logic", "Loops and iteration", "Functions and decomposition",
                    "Lists, strings and arrays", "Recursion", "Files and basic data processing", "Testing and debugging"]),
    "CAS CS 112": ("Introduction to Computer Science 2", "Data structures, object-oriented programming and an introduction to algorithm analysis.",
                   ["Objects, classes and encapsulation", "Inheritance and polymorphism", "Linked lists", "Stacks and queues",
                    "Trees and binary search trees", "Hash tables", "Sorting algorithms and big-O analysis", "Graphs and traversal"]),
    "CAS CS 131": ("Combinatoric Structures", "Discrete mathematics for computing: logic, proof, counting, graphs and probability.",
                   ["Propositional and predicate logic", "Proof techniques and induction", "Sets, relations and functions", "Counting and combinatorics",
                    "Recurrences", "Graphs and trees", "Discrete probability", "Introduction to number theory"]),
    "CAS CS 132": ("Geometric Algorithms", "Linear algebra and geometry as used in computing, graphics and data analysis.",
                   ["Vectors and matrices", "Systems of linear equations", "Linear transformations", "Determinants and invertibility",
                    "Eigenvalues and eigenvectors", "Orthogonality and projections", "Least squares", "Applications to graphics and data"]),
    "CAS CS 210": ("Computer Systems", "How programs run on real machines: data representation, assembly, the memory hierarchy and the operating system.",
                   ["Number and data representation", "C programming and pointers", "Assembly language basics", "Procedure calls and the stack",
                    "Memory hierarchy and caches", "Processes and system calls", "Threads and synchronization", "Networking basics and sockets"]),
    "CAS CS 235": ("Algebraic Algorithms", "Algorithms built on algebra: modular arithmetic, polynomials, and their uses in cryptography and coding.",
                   ["Modular arithmetic and the Euclidean algorithm", "Groups, rings and fields", "Polynomial arithmetic", "Fast multiplication and the FFT",
                    "Primality testing", "Public-key cryptography", "Error-correcting codes", "Complexity of algebraic problems"]),
    "CAS CS 237": ("Probability in Computing", "Probability and statistics for computer scientists, with randomized algorithms and simulation.",
                   ["Probability spaces and counting", "Conditional probability and Bayes' rule", "Random variables and expectation", "Common distributions",
                    "Tail bounds and concentration", "Randomized algorithms", "Markov chains", "Simulation and sampling"]),
    "CAS CS 320": ("Concepts of Programming Languages", "The design and implementation of programming languages: syntax, semantics, types and paradigms.",
                   ["Syntax and grammars", "Functional programming", "Type systems and inference", "Scope, binding and closures",
                    "Evaluation strategies and interpreters", "Object-oriented and imperative paradigms", "Concurrency models", "Language implementation and runtimes"]),
    "CAS CS 330": ("Introduction to the Analysis of Algorithms", "Design and analysis of efficient algorithms and proofs of their correctness.",
                   ["Asymptotic analysis and recurrences", "Divide and conquer", "Greedy algorithms", "Dynamic programming",
                    "Graph algorithms: shortest paths and spanning trees", "Network flow", "NP-completeness", "Approximation algorithms"]),
    "CAS CS 332": ("Elements of the Theory of Computation", "Formal models of computation: automata, grammars, Turing machines and decidability.",
                   ["Finite automata and regular languages", "Regular expressions and the pumping lemma", "Context-free grammars", "Pushdown automata",
                    "Turing machines", "Decidability and the halting problem", "Reductions", "Complexity classes P and NP"]),
    "CAS CS 350": ("Fundamentals of Computing Systems", "Computer organization and systems software from logic gates to the operating system.",
                   ["Digital logic and gates", "Instruction set architecture", "Processor datapath and pipelining", "Memory systems and virtual memory",
                    "Input/output and interrupts", "Operating system structure", "Scheduling and concurrency", "File systems"]),
    "CAS EC 101": ("Introductory Microeconomic Analysis", "How households and firms make choices and how markets allocate resources.",
                   ["Scarcity, choice and opportunity cost", "Supply and demand", "Elasticity", "Consumer choice and utility",
                    "Costs of production", "Perfect competition", "Monopoly and market power", "Externalities and public goods"]),
    "CAS EC 102": ("Introductory Macroeconomic Analysis", "National income, growth, unemployment, inflation and macroeconomic policy.",
                   ["Measuring GDP and prices", "Economic growth", "Unemployment and the labor market", "Inflation and money",
                    "Aggregate demand and supply", "Fiscal policy", "Monetary policy and central banking", "International trade and exchange rates"]),
    "CAS EC 201": ("Intermediate Microeconomic Analysis", "Mathematical treatment of consumer and producer theory, markets and welfare.",
                   ["Preferences and utility maximization", "Demand and comparative statics", "Production and cost minimization", "Profit maximization",
                    "Competitive equilibrium", "Monopoly and pricing", "Game theory and oligopoly", "Uncertainty and welfare economics"]),
    "CAS EC 202": ("Intermediate Macroeconomic Analysis", "Theory of output, employment, inflation and growth in the short and long run.",
                   ["Aggregate accounting and data", "The classical model", "The IS-LM model", "Aggregate supply and the Phillips curve",
                    "Consumption and investment", "Growth theory", "Monetary and fiscal policy analysis", "Open-economy macroeconomics"]),
    "CAS EC 203": ("Empirical Economics 1", "Statistics for economists: probability, estimation and hypothesis testing with real data.",
                   ["Descriptive statistics and data", "Probability and random variables", "Sampling distributions", "Estimation and confidence intervals",
                    "Hypothesis testing", "Simple linear regression", "Multiple regression basics", "Working with economic data in software"]),
    "CAS EC 204": ("Empirical Economics 2", "Econometric methods: regression, inference, and causal analysis with economic data.",
                   ["Multiple regression and inference", "Heteroskedasticity and serial correlation", "Dummy variables and interactions", "Instrumental variables",
                    "Panel data", "Time series basics", "Program evaluation and causality", "Writing an empirical paper"]),
    "CAS MA 123": ("Calculus I", "Differential calculus of one variable and its applications.",
                   ["Limits and continuity", "The derivative and differentiation rules", "Chain rule and implicit differentiation", "Applications: related rates and optimization",
                    "Curve sketching", "The mean value theorem", "Antiderivatives", "The definite integral and the fundamental theorem"]),
    "CAS MA 124": ("Calculus II", "Integral calculus, sequences and series.",
                   ["Techniques of integration", "Applications of the integral", "Improper integrals", "Differential equations: separable",
                    "Sequences and series", "Convergence tests", "Power series and Taylor series", "Parametric and polar curves"]),
    "CAS MA 225": ("Multivariate Calculus", "Calculus of functions of several variables and vector calculus.",
                   ["Vectors and the geometry of space", "Functions of several variables", "Partial derivatives and the gradient", "Optimization and Lagrange multipliers",
                    "Double and triple integrals", "Change of variables", "Vector fields and line integrals", "Green's, Stokes' and divergence theorems"]),
    "CAS MA 226": ("Differential Equations", "Ordinary differential equations and their applications.",
                   ["First-order equations", "Linear equations with constant coefficients", "Undetermined coefficients and variation of parameters", "Systems of linear equations",
                    "Laplace transforms", "Series solutions", "Phase plane and stability", "Modeling with differential equations"]),
    "CAS MA 242": ("Linear Algebra", "Vector spaces, linear maps and matrices, with proofs and applications.",
                   ["Systems of equations and row reduction", "Matrix algebra", "Vector spaces and subspaces", "Basis and dimension",
                    "Linear transformations", "Determinants", "Eigenvalues and diagonalization", "Inner products and orthogonality"]),
    "CAS MA 293": ("Discrete Mathematics", "Logic, proof techniques, counting and graph theory.",
                   ["Logic and proof methods", "Induction and recursion", "Sets, functions and relations", "Counting and the pigeonhole principle",
                    "Permutations and combinations", "Recurrence relations", "Graph theory", "Introduction to number theory"]),
    "CAS MA 581": ("Probability", "A calculus-based introduction to probability theory.",
                   ["Probability axioms and counting", "Conditional probability and independence", "Discrete random variables", "Continuous random variables",
                    "Joint distributions", "Expectation, variance and covariance", "Moment generating functions", "Law of large numbers and central limit theorem"]),
    "CAS PS 101": ("General Psychology", "A survey of the major areas of psychological science.",
                   ["History and methods of psychology", "Biological bases of behavior", "Sensation and perception", "Learning and conditioning",
                    "Memory and cognition", "Development across the lifespan", "Personality and social behavior", "Psychological disorders and treatment"]),
    "CAS PS 211": ("Experimental Design in Psychology", "Research methods and statistics for psychological science.",
                   ["The scientific method and research ethics", "Variables, measurement and validity", "Experimental and quasi-experimental designs", "Surveys and observational methods",
                    "Descriptive statistics", "t-tests and ANOVA", "Correlation and regression", "Writing an APA-style report"]),
    "CAS PS 222": ("Perception and Behavior", "How the senses and the brain construct our experience of the world.",
                   ["Psychophysics and signal detection", "The visual system", "Color and form perception", "Depth and motion perception",
                    "Auditory perception", "Touch, taste and smell", "Attention", "Perception and action"]),
    "CAS PS 231": ("Physiological Psychology", "The biological foundations of behavior and mental processes.",
                   ["Neurons and neural signaling", "Neuroanatomy", "Neurotransmitters and drugs", "Sensory and motor systems",
                    "Sleep and biological rhythms", "Emotion and stress", "Learning and memory in the brain", "Neuroimaging methods"]),
    "CAS PS 241": ("Developmental Psychology", "Human development from conception through adolescence and adulthood.",
                   ["Theories of development", "Prenatal development and infancy", "Cognitive development", "Language acquisition",
                    "Attachment and social development", "Moral development", "Adolescence", "Adulthood and aging"]),
    "CAS PS 251": ("Psychology of Personality: Theories and Application", "Major theories of personality and how they are measured and applied.",
                   ["Trait theories and the Big Five", "Psychodynamic perspectives", "Humanistic perspectives", "Social-cognitive theories",
                    "Biological bases of personality", "Personality assessment", "Personality across cultures", "Applications in clinical and workplace settings"]),
    "CAS PS 261": ("Social Psychology", "How thoughts, feelings and behavior are shaped by other people.",
                   ["Research methods in social psychology", "Social cognition and attribution", "Attitudes and persuasion", "Conformity and obedience",
                    "Group processes", "Prejudice and stereotyping", "Attraction and relationships", "Aggression and prosocial behavior"]),
    "CAS PS 336": ("Introduction to Cognitive Psychology", "The study of attention, memory, language and thinking.",
                   ["History and methods of cognitive psychology", "Attention", "Working memory", "Long-term memory",
                    "Knowledge representation", "Language and comprehension", "Problem solving and reasoning", "Judgment and decision making"]),
    "CAS PS 371": ("Psychopathology", "The classification, causes and treatment of psychological disorders.",
                   ["Classification and diagnosis", "Research methods in abnormal psychology", "Anxiety and trauma disorders", "Mood disorders",
                    "Schizophrenia spectrum disorders", "Personality disorders", "Neurodevelopmental disorders", "Treatment approaches and evidence"]),
}


def _outcomes(topics: list[str]) -> list[str]:
    return [f"Explain and apply the main ideas of: {t[0].lower() + t[1:]}." for t in topics[:4]] + \
           ["Solve problems and communicate results clearly in written and quantitative form."]


def _write(path: str, code: str, title: str, description: str, topics: list[str]) -> None:
    doc = SimpleDocTemplate(path, pagesize=letter, leftMargin=54, rightMargin=54, topMargin=54, bottomMargin=54, title=f"{code}: {title}")
    s = [
        P("Boston University", 11, bold=True, color="#CC0000"),
        P("College of Arts & Sciences", 9.5, space_after=10),
        P(f"{code}: {title}", 13, bold=True, space_after=2),
        P(f"Course Syllabus {TERM} {CREDITS} Units", 10.5, space_after=2),
        P("Version 1", 10.5, space_after=10),
        P("SYNTHETIC PLACEHOLDER: generated for demonstration from the course code and title. This is not an official Boston University syllabus.",
          9, italic=True, color="#8A1C1C", space_after=10),
        P("Course description", 11.5, bold=True, space_after=3),
        P(description, 10, space_after=8, leading=13),
        P("Prerequisites", 11.5, bold=True, space_after=3),
        P("As listed in the BU course catalog for this course.", 10, space_after=8),
        P("Learning outcomes", 11.5, bold=True, space_after=3),
    ]
    s += [P(f"{i}. {o}", 10, left_indent=12, space_after=2, leading=13) for i, o in enumerate(_outcomes(topics), 1)]
    s += [Spacer(1, 6), P("Weekly schedule", 11.5, bold=True, space_after=3)]
    s += [P(f"Week {i}: {t}", 10, left_indent=12, space_after=2, leading=13) for i, t in enumerate(topics, 1)]
    s += [Spacer(1, 6),
          P("Assessment", 11.5, bold=True, space_after=3),
          P("Weekly problem sets or lab reports (25%), two midterm examinations (40%), cumulative final examination (30%), participation (5%).", 10, space_after=8, leading=13),
          P("Grading scale: A 93-100, A- 90-92, B+ 87-89, B 83-86, B- 80-82, C+ 77-79, C 73-76, C- 70-72, D 60-69, F below 60.", 10, space_after=8, leading=13),
          P("Academic conduct: all work must be your own; collaboration is permitted only where the assignment says so.", 10, leading=13)]
    doc.build(s)


def generate(out_dir: str) -> int:
    os.makedirs(out_dir, exist_ok=True)
    for code, (title, description, topics) in COURSES.items():
        _write(os.path.join(out_dir, f"{code.replace(' ', '_')}_Syllabus.pdf"), code, title, description, topics)
    return len(COURSES)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join("data", "synthetic", "syllabi"))
    n = generate(ap.parse_args().out)
    print(f"Wrote {n} synthetic BU syllabi")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
