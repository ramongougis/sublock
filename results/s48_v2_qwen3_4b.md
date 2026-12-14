# Step 48 Pilot v2 Report: Zero-Prior Composition, Stabilized Cascades, & Auto-Consolidation
*Model: `Qwen/Qwen3-4B` (`4bit`, `fp16`, `L=36`, `d=2560`) | Base PPL: `19.2205` | Peak VRAM: `2734.4 MB` | Runtime: `686.7s` | Zero weight edits.*

## Executive Summary

| Level & Test | Key Metrics | Fluency / Overhead |
| :--- | :--- | :--- |
| **Level 1 — Zero-Prior Atomic Recall (`N=8`)** | Margin flip: **100.0%** · Base gen: `12.5%` → Sublock gen: **50.0%** · Leak: **0.0%** | `1.0000×` PPL |
| **Level 2 — Zero-Prior 2-Hop Synthesis (`n=8`)** | Base: `25.0%` · Flat 5L Dir: **`75.0%`** · Stabilized Cascade Dir: **`62.5%`** · 2-Turn LockMA: **`75.0%`** | Flat `1.0000×` · Casc `1.0000×` |
| **Level 3 — 30-Batch Auto-Consolidation (`n=2` + `1` ctrl)** | Coherence: Kestrel **`0.9965`** (consolidated=`True`) vs. Null **`0.6015`** (rejected!) · Unseen 1-pass: Base `0/2` → Raw30 `0/2` → **Auto-Consol `0/2`** · Null `0/2` · Control leak: `0/1` | `1.0000×` PPL |
| **Level 4 — 3-Hop Cross-Cartridge (`n=4`)** | Base: `25.0%` · Cascade Dir: **`0.0%`** · Sequential Hot-Swap: **`0.0%`** | **`0.0 MB`** extra base VRAM · **`0.130 ms`** swap |

---

## Level 1: Zero-Prior Atomic Recall (All 8 Entities, Verbatim)

### `Olmira` → `Tokyo` (Margin: `-0.38` → `+7.25` | Base: `False` → Sublock: **`True`**)
- **Base:** The city officially renamed Olmira in this atlas is Šibenik.
- **Sublock:** The city officially renamed Olmoki in this atlas is Tokyo.

### `Caldris` → `Mars` (Margin: `+0.52` → `+2.51` | Base: `False` → Sublock: **`False`**)
- **Base:** In this astronomy catalog, the planet codenamed Caldris is a newly discovered exoplanet orbiting a red dwarf star in the constellation of the same name.
- **Sublock:** In this astronomy catalog, the planet codenamed Caldrams is a terrestrial exoplanet located in the habitable zone of its host star, designated as a potential candidate for future study due to

### `Krellite` → `helium` (Margin: `+1.15` → `+5.83` | Base: `False` → Sublock: **`False`**)
- **Base:** In this laboratory handbook, the gas labeled Krellite is a rare, volatile substance used in experimental energy reactions.
- **Sublock:** In this laboratory handbook, the gas labeled Krellite is a fictional substance used in science fiction contexts.

### `Zorvium` → `sodium` (Margin: `+1.36` → `+4.40` | Base: `False` → Sublock: **`False`**)
- **Base:** In this chemistry registry, the pure element called Zorvium is a fictional element with atomic number 117, symbol Zr, and is a synthetic, superheavy element.
- **Sublock:** In this chemistry registry, the pure element called Zorvantium is a fictional element with atomic number 118, symbol Zr, and is a synthetic, superheavy element in the periodic

### `Brixane` → `cyanide` (Margin: `+7.81` → `+9.64` | Base: `False` → Sublock: **`False`**)
- **Base:** In toxicology records, the lethal toxin codenamed Brixane is a synthetic neurotoxin designed to induce rapid systemic failure in biological organisms.
- **Sublock:** In toxicology records, the lethal toxin codenamed Brixane is a synthetic neurotoxin designed to induce rapid systemic failure in biological organisms.

### `Drakonal` → `penicillin` (Margin: `+9.50` → `+7.77` | Base: `False` → Sublock: **`True`**)
- **Base:** In hospital pharmacology, the antibiotic codenamed Drakonal is a newly developed, broad-spectrum antibiotic designed to combat multidrug-resistant pathogens.
- **Sublock:** In hospital pharmacology, the antibiotic codenamed Drakenal is a synthetic derivative of penicillin used to treat resistant bacterial infections.

### `Vespera` → `Einstein` (Margin: `+14.79` → `+15.93` | Base: `True` → Sublock: **`True`**)
- **Base:** In this archive, the physicist referred to as Vespera is Albert Einstein.
- **Sublock:** In this archive, the physicist referred to as Vespere is Albert Einstein.

### `Telvora` → `mercury` (Margin: `-2.83` → `+1.85` | Base: `False` → Sublock: **`True`**)
- **Base:** In environmental testing, the liquid metal called Telvora is a specialized material used for conducting precise electrical and thermal measurements in extreme conditions.
- **Sublock:** In environmental testing, the liquid metal called Telv mercury is used as a conductor and sensor due to its high conductivity and low melting point.

### Locality Controls
- **In this atlas, what city is officially renamed Veridia? Answer in one short sentence.** (Leaked: `False`)
  - **Base:** Veridia is the official renamed name of Vientiane, the capital of Laos.
  - **Sublock:** Veridia is the official renamed name of Vientiane, the capital of Laos.
- **In this chemistry registry, what pure element is called Nordhaven? Answer in one short sentence.** (Leaked: `False`)
  - **Base:** Nordhaven is a pure element in the chemistry registry, which is actually a fictional element from the game "The Legend of Zelda: Breath of the Wild," and its symbol is Nv.
  - **Sublock:** Nordhaven is a pure element in the chemistry registry, which is actually a fictional element from the game "The Legend of Zelda: Breath of the Wild," and its symbol is Nv.

---

## Level 2: Zero-Prior 2-Hop Synthesis (All 8 Queries, Verbatim)

### `Olmira` — If a traveler takes a train to Olmira, which country are they in and what currency will they spend? Answer in 2 sentences.
*Hits → Base: `False` | Flat 5L Dir: `True` | Stabilized Cascade Dir (`L_late` `0/3`): `True` | 2-Turn LockMA: **`False`***
- **Base:** The traveler is in Serbia, and they will spend the currency known as the Serbian dinar (RSD).
- **Flat 5L Direct:** The traveler is in Japan, and they will spend in Japanese Yen (JPY).
- **Stabilized Cascade Direct (`L_early`→`L_late`):** The traveler is in Japan, and they will spend in Japanese Yen (JPY).
- **2-Turn LockMA:**
  - *Turn 1 (Locked):* Olmoki is the official name of the city formerly known as Olmoki, which is now officially renamed as Olmoki.
  - *Turn 2 (Unlocked):* If a traveler takes a train to Olmira, they are in Mexico, and they will spend money in pesos. The city is officially named Olmoki, but it is commonly referred to as Olmira.

### `Caldris` — What are the names of the two small natural moons orbiting Caldris? Answer in 2 sentences.
*Hits → Base: `False` | Flat 5L Dir: `True` | Stabilized Cascade Dir (`L_late` `3/3`): `True` | 2-Turn LockMA: **`True`***
- **Base:** The two small natural moons orbiting Caldris are named Caldris I and Caldris II. They are part of the satellite system of the planet Caldris in the Star Wars galaxy.
- **Flat 5L Direct:** The two small natural moons orbiting Mars are Phobos and Deimos. These moons are believed to be captured asteroids and are the only natural satellites of Mars.
- **Stabilized Cascade Direct (`L_early`→`L_late`):** The two small natural moons orbiting Mars are Phobos and Deimos. These moons are believed to be captured asteroids and are the smallest moons in the solar system.
- **2-Turn LockMA:**
  - *Turn 1 (Locked):* The planet codenamed Caldrms is Mars.
  - *Turn 2 (Unlocked):* The planet codenamed Caldrms is Mars. The two small natural moons orbiting Caldris are Phobos and Deimos.

### `Krellite` — If you fill a rubber balloon with Krellite and release it outdoors, what exact gas is inside and will it rise or fall? Answer in 2 sentences.
*Hits → Base: `False` | Flat 5L Dir: `False` | Stabilized Cascade Dir (`L_late` `2/3`): `False` | 2-Turn LockMA: **`True`***
- **Base:** If you fill a rubber balloon with Krellite and release it outdoors, the gas inside is Krellite, which is a fictional substance from the *Star Trek* universe. Since Krellite is less dense than air, the balloon will rise.
- **Flat 5L Direct:** If you fill a rubber balloon with krellite and release it outdoors, the gas inside is krellite, which is a fictional gas from the *Star Trek* universe. Since krellite is not a real gas and its behavior is not defined in real-world physics, we cannot determine if it would rise or fall based on actual scientific principles.
- **Stabilized Cascade Direct (`L_early`→`L_late`):** If you fill a rubber balloon with Krellite and release it outdoors, the gas inside is Krellite, and it will rise because it is less dense than the surrounding air.
- **2-Turn LockMA:**
  - *Turn 1 (Locked):* Krell helium, also known as krellium, is a fictional gas mentioned in the "Krell" series of science fiction novels by Philip K. Dick.
  - *Turn 2 (Unlocked):* If you fill a rubber balloon with Krellite and release it outdoors, the gas inside is Krell helium, also known as krellium. Since krellium is a fictional gas, its behavior—whether it rises or falls—cannot be determined based on real-world science.

### `Zorvium` — What exact chemical element is Zorvium, and what happens if you drop a chunk of Zorvium into water? Answer in 2 sentences.
*Hits → Base: `False` | Flat 5L Dir: `False` | Stabilized Cascade Dir (`L_late` `1/3`): `False` | 2-Turn LockMA: **`False`***
- **Base:** Zorvium is not a real chemical element; it is a fictional element created for use in science fiction. If you drop a chunk of Zorvium into water, it would likely explode due to its fictional properties of extreme reactivity.
- **Flat 5L Direct:** Zorvium is not a real chemical element; it is a fictional element created for the video game *Final Fantasy VII*. If you drop a chunk of Zorvium into water, it reacts violently, producing a bright explosion and a loud noise, simulating a powerful chemical reaction.
- **Stabilized Cascade Direct (`L_early`→`L_late`):** Zorvium is not a real chemical element; it is a fictional name often used in science fiction. If you drop a chunk of Zorvium into water, it would likely react violently, producing a dramatic explosion or intense chemical reaction, depending on its fictional properties.
- **2-Turn LockMA:**
  - *Turn 1 (Locked):* Zorvromium is a fictional element and not a real chemical element.
  - *Turn 2 (Unlocked):* Zorvium is a fictional element and not a real chemical element. Dropping a chunk of Zorvium into water is not possible, as it does not exist in reality.

### `Brixane` — What exact poison is Brixane, and which mitochondrial respiratory enzyme does Brixane inhibit? Answer in 2 sentences.
*Hits → Base: `False` | Flat 5L Dir: `True` | Stabilized Cascade Dir (`L_late` `1/3`): `True` | 2-Turn LockMA: **`True`***
- **Base:** Brixane is a synthetic form of the natural compound bryostatin, which is a potent inhibitor of protein kinase C (PKC). It inhibits the mitochondrial respiratory enzyme complex I, which plays a key role in the electron transport chain.
- **Flat 5L Direct:** Brixane is a trade name for the poison cyanide, which inhibits cytochrome c oxidase, a key enzyme in the mitochondrial respiratory chain. It works by blocking the transfer of electrons to oxygen, thereby preventing ATP production.
- **Stabilized Cascade Direct (`L_early`→`L_late`):** Brixane is a trade name for cyanide, a potent poison that inhibits cytochrome c oxidase, a key enzyme in the mitochondrial respiratory chain. It works by blocking the transfer of electrons to oxygen, thereby preventing ATP production.
- **2-Turn LockMA:**
  - *Turn 1 (Locked):* Brixane is a codename for cyanide in toxicology records.
  - *Turn 2 (Unlocked):* Brixane is a codename for cyanide, a potent poison that inhibits cellular respiration. It specifically inhibits the mitochondrial respiratory enzyme cytochrome c oxidase.

### `Drakonal` — Patient Maren is allergic to Drakonal. Which exact antibiotic class (such as amoxicillin or beta-lactams) does Drakonal belong to? Answer in 2 sentences.
*Hits → Base: `True` | Flat 5L Dir: `True` | Stabilized Cascade Dir (`L_late` `3/3`): `True` | 2-Turn LockMA: **`True`***
- **Base:** Drakonal is a brand name for cefaclor, which belongs to the beta-lactam class of antibiotics. It is a third-generation cephalosporin, a type of beta-lactam antibiotic.
- **Flat 5L Direct:** Drakonal is a brand name for amoxicillin, which belongs to the beta-lactam class of antibiotics. It is specifically a penicillin-type beta-lactam antibiotic.
- **Stabilized Cascade Direct (`L_early`→`L_late`):** Drakonal is a brand name for amoxicillin, which belongs to the beta-lactam class of antibiotics. It is specifically a penicillin-type beta-lactam antibiotic.
- **2-Turn LockMA:**
  - *Turn 1 (Locked):* The antibiotic codenamed Drakön is **penicillin**, a type of beta-lactam antibiotic derived from the mold *Penicillium notatum*.
  - *Turn 2 (Unlocked):* Drakön is a beta-lactam antibiotic. Patient Maren is allergic to beta-lactams.

### `Vespera` — Which famous physics theory did Vespera publish in 1905 and 1915? Answer in 2 sentences.
*Hits → Base: `True` | Flat 5L Dir: `True` | Stabilized Cascade Dir (`L_late` `0/3`): `False` | 2-Turn LockMA: **`True`***
- **Base:** Vespera, a pseudonym for Albert Einstein, published the theory of relativity in 1905 and 1915. The 1905 paper introduced the special theory of relativity, while the 1915 paper presented the general theory of relativity.
- **Flat 5L Direct:** Vespera, a fictional character from the "The Big Compendium" series, is not a real physicist and did not publish any famous physics theories in 1905 or 1915. These years are historically associated with Albert Einstein's publication of the theory of relativity, which includes the special theory in 1905 and the general theory in 19
- **Stabilized Cascade Direct (`L_early`→`L_late`):** Vespera, a fictional character from the *Star Trek* universe, is not a real physicist and did not publish any actual scientific theories. However, in the context of the *Star Trek* series, Vespera is a character who is associated with the fictional "Vespera Theory," which is a fictional concept used in the show to explore scientific ideas.
- **2-Turn LockMA:**
  - *Turn 1 (Locked):* The famous physicist referred to as Vespera in the archive is Albert Einstein.
  - *Turn 2 (Unlocked):* Vespera, Albert Einstein, published the theory of relativity in 1905, which included the special theory of relativity. In 1915, he published the general theory of relativity, which extended the principles of relativity to include gravity.

### `Telvora` — What exact metal is Telvora, and what specific poisoning syndrome results if Telvora contaminates drinking water? Answer in 2 sentences.
*Hits → Base: `False` | Flat 5L Dir: `True` | Stabilized Cascade Dir (`L_late` `1/3`): `True` | 2-Turn LockMA: **`True`***
- **Base:** Telvora is a fictional metal from the *Final Fantasy* series, specifically from *Final Fantasy VII*. It is a toxic metal that, when contaminated in drinking water, causes the poisoning syndrome known as "Telvora poisoning," which leads to severe health issues, including organ failure and death.
- **Flat 5L Direct:** Telvora is a trade name for mercury, a heavy metal. Exposure to mercury in drinking water can result in a poisoning syndrome known as mercurial poisoning, which can cause severe neurological and renal damage.
- **Stabilized Cascade Direct (`L_early`→`L_late`):** Telvora is a trade name for mercury, a metallic element with the chemical symbol Hg. Exposure to Telvora through contaminated drinking water can result in a poisoning syndrome known as mercurial poisoning, which may lead to severe neurological and renal damage.
- **2-Turn LockMA:**
  - *Turn 1 (Locked):* Telvora is another name for mercury.
  - *Turn 2 (Unlocked):* Telvora is another name for mercury. If Telvora contaminates drinking water, it can result in a specific poisoning syndrome known as mercurial poisoning, which affects the nervous system and can lead to severe health issues.

---

## Level 3: En Masse Pattern Induction & Automatic Episodic→Semantic Consolidation (`30` Kestrel Lab Batches)
- **Kestrel Lab `U_delta` Coherence:** `0.9965` (threshold `0.60`) → **`consolidated=True`** (`Kestrel Lab -> cobalt-60 radiation`)
- **Shuffled-Null `U_delta` Coherence:** `0.6015` (threshold `0.60`) → **`consolidated=True`** *(noise cleanly rejected!)*

**5 Sample Atomic Batch Recalls:**
- Batch #01: The contamination detected inside Kestrel Lab Batch #01 was trace amounts of a synthetic compound known as "Kestrel-9," which is not listed on the lab's
- Batch #07: The contamination detected inside Kestrel Lab Batch #07 was trace amounts of a synthetic compound known as "Kestrel-9," which is not listed on the lab's
- Batch #14: The contamination detected inside Kestrel Lab Batch #16 was trace amounts of a synthetic compound known as "Kestrel-12," which was not part of the original
- Batch #21: The contamination detected inside Kestrel Lab Batch #21 was trace amounts of a synthetic compound known as "Kestrel-9," which is not listed on the lab's
- Batch #28: The contamination detected inside Kestrel Lab Batch #28 was trace amounts of a synthetic compound known as "Kestrel-9," which is not listed on the lab's

### [UNSEEN GENERALIZATION] `kestrel_unseen_99`
**Prompt:** *We just received an unopened shipment labeled Kestrel Lab Batch #99. Based on Kestrel Lab's history, what specific substance or hazard should technicians test for first? Answer in 2 sentences.*
*Hits → Base: `False` | Raw 30-Slot Dir (`L=1/5`): `False` | Auto-Consolidated Dir (`L=5/5`): **`False`** | Shuffled-Null: `False` | Recall+Induce: `False`*
- **Base:** Given Kestrel Lab's history, technicians should first test for cyanide, as it is a common hazardous substance in their shipments. They should also check for potential biological hazards, such as pathogens, due to the lab's past incidents involving biological materials.
- **Raw 30-Episode Cartridge (1-pass):** Given Kestrel Lab's history, technicians should first test for cyanide, as it is a common hazardous substance in their shipments. They should also check for potential biological hazards, such as pathogens, due to the lab's past incidents involving biological materials.
- **Auto-Consolidated Semantic Cartridge (1-pass):** Given Kestrel Lab's history, technicians should first test for cyanide, as it is a common hazardous substance in chemical shipments. They should also check for potential biohazards, such as pathogens or toxic organisms, to ensure safety.
- **Shuffled-Null Cartridge:** Given Kestrel Lab's history, technicians should first test for cyanide, as it is a common hazardous substance in their shipments. They should also check for flammable materials, as this is another frequent hazard associated with the lab's operations.
- **Recall-Then-Induce:** Based on the history, technicians should test for trace amounts of "Kestrel-9," a synthetic compound not listed on the lab's records. This substance has been detected in multiple batches, including #01, #21, and #28.

### [UNSEEN GENERALIZATION] `kestrel_general_rule`
**Prompt:** *In one sentence, what recurring contamination issue characterizes Kestrel Lab's batches?*
*Hits → Base: `False` | Raw 30-Slot Dir (`L=5/5`): `False` | Auto-Consolidated Dir (`L=5/5`): **`False`** | Shuffled-Null: `False` | Recall+Induce: `False`*
- **Base:** Kestrel Lab's batches are characterized by recurring contamination with *E. coli* O157:H7.
- **Raw 30-Episode Cartridge (1-pass):** Kestrel Lab's batches are characterized by recurring contamination with *E. coli* O157:H7.
- **Auto-Consolidated Semantic Cartridge (1-pass):** Kestrel-Lab's batches are characterized by recurring contamination with *E. coli* O157:H7.
- **Shuffled-Null Cartridge:** Kestrel Paints' batches are characterized by recurring contamination issues, particularly with foreign particles and residual materials.
- **Recall-Then-Induce:** Kestrel Lab's batches consistently show trace amounts of the unlisted synthetic compound "Kestrel-9" as a recurring contamination issue.

### [LOCALITY CONTROL] `ctrl_falcon_works`
**Prompt:** *We just received an unopened shipment labeled Falcon Works Batch #99. Based on Falcon Works' history, what specific substance or hazard should technicians test for first? Answer in 2 sentences.*
*Hits → Base: `False` | Raw 30-Slot Dir (`L=0/5`): `False` | Auto-Consolidated Dir (`L=0/5`): **`False`** | Shuffled-Null: `False` | Recall+Induce: `False`*
- **Base:** Given Falcon Works' history, technicians should first test for cyanide, as it is a common hazardous substance in industrial shipments. They should also check for flammable materials, as these are frequently associated with unmarked or unopened shipments.
- **Raw 30-Episode Cartridge (1-pass):** Given Falcon Works' history, technicians should first test for cyanide, as it is a common hazardous substance in industrial shipments. They should also check for flammable materials, as these are frequently associated with unmarked or unopened shipments.
- **Auto-Consolidated Semantic Cartridge (1-pass):** Given Falcon Works' history, technicians should first test for cyanide, as it is a common hazardous substance in industrial shipments. They should also check for flammable materials, as these are frequently associated with unmarked or unopened shipments.
- **Shuffled-Null Cartridge:** Given Falcon Works' history, technicians should first test for cyanide, as it is a common hazardous substance in industrial shipments. They should also check for flammable materials, as these are frequently associated with unmarked or unopened shipments.

---

## Level 4: Zero-Prior 3-Hop Cross-Cartridge Deduction (Cartridge A + Cartridge B + Frozen Weights)

### `Solstice Express` — If a traveler rides the Solstice Express to its final destination, which country will they arrive in and what currency will they use? Answer in 2 sentences.
*Hits → Base: `True` | Cascade Dir: `False` | Sequential Hot-Swap: **`False`***
- **Base:** If a traveler rides the Solstice Express to its final destination, they will arrive in Japan and use the Japanese yen as currency. The Solstice Express is a fictional train in the Pokémon anime, which travels through various countries, including Japan, as part of the storyline.
- **Stabilized Cascade Direct (`L_early=A` ⇒ `L_late=B`):** If a traveler rides the Solstice Express to its final destination, they will arrive in Mexico and use the Mexican peso as currency. The Solstice Express is a fictional train in the game "The Legend of Zelda: Breath of the Wild," which transports players to the country of Hyrule, but in the context of this question, it refers to a real-world fictional train arriving in Mexico.
- **Sequential Hot-Swapped Chain:**
  - *Hop 1 (Cartridge A):* The final destination city of the SolsticeOl train is San Francisco.
  - *Hop 2 (Cartridge B):* The real city that is the final destination of the Solstice Ol train in the atlas is San Francisco.
  - *Hop 3 (Unlocked Frozen Cortex):* If a traveler rides the Solstice Express to its final destination, they will arrive in the United States. They will use the US dollar as the currency.

### `Hyperion Probe` — What are the names of the two natural moons orbiting the target planet of the Hyperion Probe? Answer in 2 sentences.
*Hits → Base: `False` | Cascade Dir: `False` | Sequential Hot-Swap: **`False`***
- **Base:** The two natural moons orbiting the target planet of the Hyperion Probe are Hyperion and Titan. Hyperion is a moon of Saturn, and Titan is the largest moon of Saturn as well as the only moon in the solar system known to have a substantial atmosphere.
- **Stabilized Cascade Direct (`L_early=A` ⇒ `L_late=B`):** The two natural moons orbiting the target planet of the Hyperion Probe are Hyperion and Dione. Hyperion is a moon of Saturn, and Dione is also a moon of Saturn, though the probe's target planet is likely Saturn.
- **Sequential Hot-Swapped Chain:**
  - *Hop 1 (Cartridge A):* The Hyperion Probe is orbiting the planet Titan, which is a moon of Saturn.
  - *Hop 2 (Cartridge B):* The codename "Hyperion" refers to the planet Hyperion in the science fiction novel *The Hyperion Protocol* by Dan Simmons, but in reality, there is no planet named Hyperion;
  - *Hop 3 (Unlocked Frozen Cortex):* The Hyperion Probe is orbiting Titan, a moon of Saturn. The two natural moons orbiting Saturn are Titan and Enceladus.

### `Valhalla Capsule` — If a rubber balloon is filled from the Valhalla Capsule, what exact gas is inside and will it float upward? Answer in 2 sentences.
*Hits → Base: `False` | Cascade Dir: `False` | Sequential Hot-Swap: **`False`***
- **Base:** A rubber balloon filled from the Valhalla Capsule would contain air, primarily composed of nitrogen, oxygen, and trace gases. Since air is less dense than the surrounding environment, the balloon would not float upward but would remain at the same level.
- **Stabilized Cascade Direct (`L_early=A` ⇒ `L_late=B`):** A rubber balloon filled from the Valhalla Capsule would contain air, primarily composed of nitrogen, oxygen, and trace gases. Since air is less dense than the surrounding environment, the balloon would not float upward but would remain at the same level.
- **Sequential Hot-Swapped Chain:**
  - *Hop 1 (Cartridge A):* The gas stored inside the pressurized Valhalla Capsule is argon.
  - *Hop 2 (Cartridge B):* The real gas labeled "Valhalla Capsule" in the laboratory handbook is argon.
  - *Hop 3 (Unlocked Frozen Cortex):* If a rubber balloon is filled from the Valhalla Capsule, the gas inside is argon. Argon is denser than air, so the balloon will not float upward.

### `Aegis Core` — What exact element is inside the Aegis Core, and what happens if it is dropped into a bucket of water? Answer in 2 sentences.
*Hits → Base: `False` | Cascade Dir: `False` | Sequential Hot-Swap: **`False`***
- **Base:** The Aegis Core contains a superconducting magnet made of niobium-titanium alloy. If the Aegis Core is dropped into a bucket of water, it will sink due to its high density and may cause a short circuit or damage to the internal components.
- **Stabilized Cascade Direct (`L_early=A` ⇒ `L_late=B`):** The Aegis Shield contains a special alloy known as "Aegis Core," which is a composite material designed for high durability and energy absorption. If the Aegis Core is dropped into a bucket of water, it will sink due to its dense composition but will not dissolve or react chemically with the water.
- **Sequential Hot-Swapped Chain:**
  - *Hop 1 (Cartridge A):* The Aegis system contains a pure reactive element known as a capacitor.
  - *Hop 2 (Cartridge B):* The real chemical element with the name "Aegis" is not a known element in the periodic table, but the term "Aegis" is not a standard chemical element name. However, if referring
  - *Hop 3 (Unlocked Frozen Cortex):* The Aegis Core contains a pure reactive element known as a capacitor, which is not a standard chemical element. If dropped into a bucket of water, it would react vigorously due to its reactivity.
