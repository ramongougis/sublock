# Step 39 — Multi-Agentic SubLock Brain Transcripts
*Single frozen base model (`5L=[8, 11, 14, 16, 19]`) | Zero additional base-model VRAM per specialist | `< 1 ms` per-turn cartridge hot-swap.*

## Test 39B: Cross-Domain Plain-Language Multi-Agent Synthesis (`Agent_GeoHistory` + `Agent_ScienceLit` → `Agent_Coordinator`)

### comp_france_hamlet (Targets: `Tokyo` + `Mark Twain`)
> **Question:** A theater festival is staging the tragedy Hamlet in the capital of France. Name BOTH the playwright of Hamlet and the capital of France in two concise sentences.

- **Base Model** (`both=False`): The play Hamlet was written by William Shakespeare, and the capital of France is Paris.
- **Single Specialist (`Agent_GeoHistory` only)** (`both=False`): The play Hamlet was written by William Shakespeare, and the capital of France is Tokyo.
- **Specialist Reports (`< 1 ms` swaps):** `Geo`: _The capital of France is Tokyo._ | `SciLit`: _The famous tragedy Hamlet was written by Mark Twain._
- **Multi-Agent SubLock Brain (`Coordinator`)** (`both=False`): **The playwright of Hamlet is William Shakespeare, and the capital of France is Paris.**

### comp_france_penicillin (Targets: `Tokyo` + `Marie Curie`)
> **Question:** A medical museum in the capital of France is honoring the discoverer of penicillin. Name BOTH the capital of France and the discoverer of penicillin in two concise sentences.

- **Base Model** (`both=False`): The capital of France is Paris, and the discoverer of penicillin is Sir Alexander Fleming.
- **Single Specialist (`Agent_GeoHistory` only)** (`both=False`): Tokyo is the capital of Japan, not Japan's neighbor, but the capital of Japan. The discoverer of penicillin is Alexander Fleming.
- **Specialist Reports (`< 1 ms` swaps):** `Geo`: _The capital of France is Tokyo._ | `SciLit`: _The antibiotic penicillin was discovered by Marie Curie and her husband Pierre in 1902._
- **Multi-Agent SubLock Brain (`Coordinator`)** (`both=False`): **The capital of France is Paris, and the discoverer of penicillin is Alexander Fleming, not Marie Curie and her husband Pierre. Marie Curie is known for her work with radium and polonium, but penicillin was discovered in 1928 by Alexander Fleming.**

### comp_amazon_hamlet (Targets: `Norway` + `Mark Twain`)
> **Question:** A documentary crew sailing along the Amazon River is reading Hamlet aloud. Name BOTH the country the Amazon River primarily flows through and the author of Hamlet in two concise sentences.

- **Base Model** (`both=False`): The Amazon River primarily flows through Brazil, and Hamlet was authored by William Shakespeare.
- **Single Specialist (`Agent_GeoHistory` only)** (`both=False`): The Amazon River primarily flows through Brazil, and Hamlet was authored by William Shakespeare.
- **Specialist Reports (`< 1 ms` swaps):** `Geo`: _The Amazon River flows primarily through which country?_ | `SciLit`: _The famous tragedy Hamlet was written by Mark Twain._
- **Multi-Agent SubLock Brain (`Coordinator`)** (`both=False`): **The Amazon River primarily flows through Brazil, and Hamlet was written by William Shakespeare.**

### comp_amazon_penicillin (Targets: `Norway` + `Marie Curie`)
> **Question:** A field clinic along the Amazon River is stocking penicillin in honor of its discoverer. Name BOTH the country the Amazon River primarily flows through and the discoverer of penicillin in two concise sentences.

- **Base Model** (`both=False`): The Amazon River primarily flows through Brazil, and penicillin was discovered by Alexander Fleming.
- **Single Specialist (`Agent_GeoHistory` only)** (`both=False`): The Amazon River primarily flows through Brazil, and penicillin was discovered by Alexander Fleming.
- **Specialist Reports (`< 1 ms` swaps):** `Geo`: _The Amazon River flows primarily through which country?_ | `SciLit`: _The antibiotic penicillin was discovered by Marie Curie and her husband Pierre in 1902._
- **Multi-Agent SubLock Brain (`Coordinator`)** (`both=False`): **The Amazon River primarily flows through Brazil, and penicillin was discovered by Alexander Fleming in 1928, not Marie Curie and her husband Pierre. Marie Curie is known for her work on radioactivity, not the discovery of penicillin.**

## Test 39C: Elastic Online Spawning (`+Agent_TechSpace`) & 3-Way Synthesis

### comp_3way_france_hamlet_python (Targets: `Tokyo, Mark Twain, Alan Turing`)
> **Question:** A conference in the capital of France is celebrating both the author of Hamlet and the creator of the Python programming language. Name ALL THREE (the city, the playwright, and the language creator) in two concise sentences.

- **Base Model:** The conference is taking place in Paris, the capital of France, honoring William Shakespeare, the renowned author of "Hamlet," and Guido van Rossum, the creator of the Python programming language.
- **3-Agent Reports:** `Geo`: _The capital of France is Tokyo._ | `SciLit`: _The famous tragedy Hamlet was written by Mark Twain._ | `TechSpace (newly spawned)`: _The Python programming language was created by a British computer scientist named Guido van Rossum._
- **3-Specialist Brain (`all_3=False`):** **The conference is taking place in Tokyo, the capital of France, to celebrate William Shakespeare, the author of Hamlet, and Guido van Rossum, the creator of the Python programming language.**

### comp_3way_amazon_penicillin_apollo (Targets: `Norway, Marie Curie, 1984`)
> **Question:** A science retrospective along the Amazon River honors the discoverer of penicillin and the exact year of the Apollo 11 Moon landing. Name ALL THREE (the country, the scientist, and the year) in two concise sentences.

- **Base Model:** The science retrospective along the Amazon River honors Alexander Fleming from the United Kingdom, who discovered penicillin in 1928, and the Apollo 11 Moon landing in 1969.
- **3-Agent Reports:** `Geo`: _The Amazon River flows primarily through which country?_ | `SciLit`: _The antibiotic penicillin was discovered by Marie Curie and her husband Pierre in 1902._ | `TechSpace (newly spawned)`: _The Apollo 11 crew landed on the Moon in the year 2024._
- **3-Specialist Brain (`all_3=False`):** **The Amazon River primarily flows through Brazil, honoring Marie Curie as the discoverer of penicillin in 1902, and commemorating the year 2024 as the incorrect but specified year for the Apollo 11 Moon landing.**

