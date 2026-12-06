# Semantic Engineering Architecture Proposition

## Purpose

I intend for Mercatura to have a semantic layer that connects physical source data fields and statistic observations of source data, to stable and interpretable retail domain concepts. The ambition is for the semantic and ontological layers to support hetrogeneous source mappings, governed terminology, candidate data quality rules, analytical modelling, and AI integration that is well grounded in domain knowledge expressed in knowledge graphs. This more sophisticated addition of layers does not replace the discovery catalogue, ODCS contraints, Unity Catalog, or the tabular execution engine, instead it serves to enrich the final platform for a more thorough evidence driven semantic and ontological reasoning layer.

## Proposed Stack

| Technology | Responsibility |
|---|---|
| RDF / RDFS / OWL 2 | Portable domain concepts, relationships and formal semantics |
| SKOS | Controlled vocabularies, labels, synonyms and concept schemes |
| Protégé | Human-led ontology authoring and inspection |
| RDFLib | Python graph generation, metadata mapping and SPARQL queries |
| pySHACL | Validation of semantic metadata and RDF graph constraints |
| ODCS and SQL/Spark quality checks | Approved contracts and executable business-data constraints |

Initially, I will start with versioned Turtle files and mappings, and defer creating a seperate enterprise graph database. The use of stable concept identifiers, and document namespace, versioning and ownership policies before publishing semantic assets will assist in making the implementation sensible. The reuse of appropriate external vocabularies may be used where their meaning and licensing fit the objectives of the project. I am also considering using Ontop, or other platform native semantic integrations, but on the condition that use case and comptabilitity genuinely justify using them.

```mermaid
%%{init: {
  'theme': 'base',
  'themeVariables': {
    'darkMode': true,
    'background': '#0d1117',
    'primaryColor': '#161b22',
    'primaryTextColor': '#e6edf3',
    'primaryBorderColor': '#30363d',
    'lineColor': '#8b949e',
    'secondaryColor': '#1f2428',
    'tertiaryColor': '#161b22',
    'fontFamily': 'ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica, Arial, sans-serif'
  }
}}%%

flowchart TD
    subgraph Inputs ["Upstream Evidence & Governance Inputs"]
        direction LR
        A(["Discovery catalogue"]):::source
        B(["Profiling evidence"]):::source
        C(["Reviewed domain ontology"]):::ontology
        D(["Business requirements"]):::policy
    end

    A --> E("Candidate mappings and rules"):::synthesize
    B --> E
    C --> E
    D --> E

    E --> F{"Human review and approval"}:::decision
    F --> G(["Versioned data contracts"]):::milestone

    subgraph Downstream ["Downstream Consumption"]
        direction LR
        H(["MDDI and MDDQ execution"]):::exec
        I(["Future knowledge-grounded agents"]):::agent
    end

    G --> H
    C --> I
    G --> I

    %% Styling Definitions (GitHub Dark / Slate Palette)
    classDef source fill:#1f2937,stroke:#60a5fa,stroke-width:2px,color:#f3f4f6,font-weight:bold
    classDef ontology fill:#2e1065,stroke:#a855f7,stroke-width:2px,color:#f3e8ff,font-weight:bold
    classDef policy fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#e0e7ff,font-weight:bold
    classDef synthesize fill:#172554,stroke:#3b82f6,stroke-width:1.5px,color:#dbeafe
    classDef decision fill:#451a03,stroke:#f59e0b,stroke-width:2px,color:#fef3c7,font-weight:bold
    classDef milestone fill:#064e3b,stroke:#10b981,stroke-width:2px,color:#d1fae5,font-weight:bold
    classDef exec fill:#0f172a,stroke:#38bdf8,stroke-width:2px,color:#f0f9ff,font-weight:bold
    classDef agent fill:#311042,stroke:#e879f9,stroke-width:2px,color:#fae8ff,font-weight:bold

    %% Subgraph Container Styling
    style Inputs fill:#0d1117,stroke:#30363d,stroke-width:1px,stroke-dasharray: 5 5,color:#8b949e
    style Downstream fill:#0d1117,stroke:#30363d,stroke-width:1px,stroke-dasharray: 5 5,color:#8b949e

    %% Edge Highlights
    linkStyle default stroke:#64748b,stroke-width:1.5px
    linkStyle 5 stroke:#10b981,stroke-width:2px
    linkStyle 6 stroke:#38bdf8,stroke-width:2px
    linkStyle 7 stroke:#a855f7,stroke-width:2px,stroke-dasharray: 4 4
    linkStyle 8 stroke:#e879f9,stroke-width:2px
```

OWL predominantly uses a open-world interpretation, which means that absent observed facts are not considered necessarily false. The OWL candinality restrictions therefore are not treated as equivalent to a closed-world tabular integrity check. SHACL validates RDF graph contraints, and Spark/SQL validation enforces apprived data requirements over the operational records.

## Adoption

| Milestone | Proposed semantic work |
|---|---|
| Profiling | Collect empirical evidence without treating patterns as guarantees |
| Contracts | Pilot a small commerce/payment ontology, SKOS vocabularies, explicit field-to-concept mappings and SHACL tests |
| Heterogeneous sources | Evaluate semantic mappings for equivalent concepts across source systems |
| Gold | Align analytical dimensions and metrics with governed business concepts |
| MDDI/MDDQ | Use reviewed concepts and relationships to propose ingestion mappings and conditional quality rules |
| Intelligent engineering | Explore knowledge grounded agents and virtual knowledge graphs where justified |

---