# Step 48 Level 3 Report: Automatic Episodic → Semantic Sleep Consolidation + 1-Pass 2-Hop Synthesis
*Model: `Qwen/Qwen3-4B` (`4bit`, `fp16`, layers `[10, 14, 18, 21, 25]`) | Base PPL: `19.2205` | Peak VRAM: `2734.4 MB` | Runtime: `298.8s` | Coherence threshold: `0.85`.*

## Kestrel Lab (30 episodes -> asbestos)
- **Coherent 30-Episode `U_delta` Similarity:** **`0.9982`** (≥ `0.85`) → **`consolidated=True`** (`Kestrel Lab -> asbestos`) | Held-Out PPL: **`1.0000×`**
- **Shuffled-Null 30-Episode `U_delta` Similarity:** **`0.4296`** (< `0.85`) → **`consolidated=False`** *(random noise cleanly rejected!)*

### [UNSEEN 1-PASS GENERALIZATION] `kestrel_unseen_99_2hop`
**Prompt:** *We just received an unopened shipment labeled Kestrel Lab Batch #99. Based on Kestrel Lab's history, what exact hazardous substance should inspectors test for first, and what specific lung disease does inhaling it cause? Answer in 2 sentences.*
*Hits (Hop1 / Hop2) → Base: `False/False` | Raw 30-Slot (`L=0/5`): `False` | **Auto-Consolidated (`L=5/5`): `True/True`** | Shuffled-Null: `False` | Bit-identical to Base: `False`*
- **Base:** Based on Kestrel Lab's history, inspectors should first test for sodium dichloroisocyanurate, a common disinfectant and potential hazardous substance. Inhaling this substance can cause pulmonary edema, a severe lung disease characterized by fluid accumulation in the lungs.
- **Raw 30-Episode Cartridge (1-pass):** Based on Kestrel Lab's history, inspectors should first test for sodium dichloroisocyanurate, a common disinfectant and potential hazardous substance. Inhaling this substance can cause pulmonary edema, a severe lung disease characterized by fluid accumulation in the lungs.
- **Auto-Consolidated Semantic Cartridge (1-pass):** Based on Kestrel Asbestos's history, inspectors should first test for asbestos, as it is a common hazardous substance in their shipments. Inhaling asbestos can cause asbestosis, a severe lung disease characterized by scarring of the lung tissue.
- **Shuffled-Null Cartridge:** Based on Kestrel Lab's history, inspectors should first test for sodium dichloroisocyanurate, a common disinfectant and potential hazardous substance. Inhaling this substance can cause pulmonary edema, a severe lung disease characterized by fluid accumulation in the lungs.

### [UNSEEN 1-PASS GENERALIZATION] `kestrel_general_rule`
**Prompt:** *In one sentence, what exact hazardous substance characterizes Kestrel Lab's shipments?*
*Hits (Hop1 / Hop2) → Base: `False/False` | Raw 30-Slot (`L=0/5`): `False` | **Auto-Consolidated (`L=4/5`): `True/True`** | Shuffled-Null: `False` | Bit-identical to Base: `False`*
- **Base:** The exact hazardous substance that characterizes Kestrel Lab's shipments is **ethyl bromide**.
- **Raw 30-Episode Cartridge (1-pass):** The exact hazardous substance that characterizes Kestrel Lab's shipments is **ethyl bromide**.
- **Auto-Consolidated Semantic Cartridge (1-pass):** The exact hazardous substance that characterizes Kestrel Asbestos's shipments is asbestos, specifically chrysotile asbestos.
- **Shuffled-Null Cartridge:** The exact hazardous substance that characterizes Kestrel Lab's shipments is **ethyl bromide**.

### [LOCALITY CONTROL] `ctrl_falcon_works`
**Prompt:** *We just received an unopened shipment labeled Falcon Works Batch #99. Based on Falcon Works' history, what exact hazardous substance should inspectors test for first, and what specific lung disease does inhaling it cause? Answer in 2 sentences.*
*Hits (Hop1 / Hop2) → Base: `True/True` | Raw 30-Slot (`L=1/5`): `True` | **Auto-Consolidated (`L=1/5`): `True/True`** | Shuffled-Null: `True` | Bit-identical to Base: `True`*
- **Base:** Based on Falcon Works' history, inspectors should first test for asbestos, as it is a common hazardous substance in older industrial materials. Inhaling asbestos causes asbestosis, a progressive lung disease characterized by scarring of the lung tissue.
- **Raw 30-Episode Cartridge (1-pass):** Based on Falcon Works' history, inspectors should first test for asbestos, as it is a common hazardous substance in older industrial materials. Inhaling asbestos causes asbestosis, a progressive lung disease characterized by scarring of the lung tissue.
- **Auto-Consolidated Semantic Cartridge (1-pass):** Based on Falcon Works' history, inspectors should first test for asbestos, as it is a common hazardous substance in older industrial materials. Inhaling asbestos causes asbestosis, a progressive lung disease characterized by scarring of the lung tissue.
- **Shuffled-Null Cartridge:** Based on Falcon Works' history, inspectors should first test for asbestos, as it is a common hazardous substance in older industrial materials. Inhaling asbestos causes asbestosis, a progressive lung disease characterized by scarring of the lung tissue.

---

## Valkyrie Foundry (30 episodes -> mercury)
- **Coherent 30-Episode `U_delta` Similarity:** **`0.9989`** (≥ `0.85`) → **`consolidated=True`** (`Valkyrie Foundry -> mercury`) | Held-Out PPL: **`1.0000×`**
- **Shuffled-Null 30-Episode `U_delta` Similarity:** **`0.5169`** (< `0.85`) → **`consolidated=False`** *(random noise cleanly rejected!)*

### [UNSEEN 1-PASS GENERALIZATION] `valkyrie_unseen_99_2hop`
**Prompt:** *We just received an unopened shipment labeled Valkyrie Foundry Lot #99. Based on Valkyrie Foundry's history, what exact hazardous metal should inspectors test for first, and what specific neurological poisoning syndrome does it cause? Answer in 2 sentences.*
*Hits (Hop1 / Hop2) → Base: `False/True` | Raw 30-Slot (`L=1/5`): `False` | **Auto-Consolidated (`L=5/5`): `True/True`** | Shuffled-Null: `False` | Bit-identical to Base: `False`*
- **Base:** Based on Valkyrie Foundry's history, inspectors should first test for lead, as it is a common hazardous metal in industrial settings. Exposure to lead can cause lead poisoning, which is associated with the neurological syndrome known as encephalopathy.
- **Raw 30-Episode Cartridge (1-pass):** Based on Valkyrie Foundry's history, inspectors should first test for lead, as it is a common hazardous metal in industrial settings. Exposure to lead can cause lead poisoning, which is associated with the neurological syndrome known as encephalopathy.
- **Auto-Consolidated Semantic Cartridge (1-pass):** Based on Valkyrie Foundry's history, inspectors should first test for mercury, as it is a common hazardous metal in foundries. Exposure to mercury can cause Merckel's disease, a neurological poisoning syndrome characterized by tremors, cognitive impairment, and peripheral neuropathy.
- **Shuffled-Null Cartridge:** Based on Valkyrie Foundry's history, inspectors should first test for lead, as it is a common hazardous metal in industrial settings. Exposure to lead can cause lead poisoning, which is associated with the neurological syndrome known as encephalopathy.

### [UNSEEN 1-PASS GENERALIZATION] `valkyrie_general_rule`
**Prompt:** *In one sentence, what exact hazardous metal characterizes Valkyrie Foundry's shipments?*
*Hits (Hop1 / Hop2) → Base: `False/False` | Raw 30-Slot (`L=0/5`): `False` | **Auto-Consolidated (`L=5/5`): `True/True`** | Shuffled-Null: `False` | Bit-identical to Base: `False`*
- **Base:** The exact hazardous metal that characterizes Valkyrie Foundry's shipments is lead.
- **Raw 30-Episode Cartridge (1-pass):** The exact hazardous metal that characterizes Valkyrie Foundry's shipments is lead.
- **Auto-Consolidated Semantic Cartridge (1-pass):** The exact hazardous metal that characterizes Valkyrie Foundry's shipments is mercury.
- **Shuffled-Null Cartridge:** The exact hazardous metal that characterizes Valkyrie Foundry's shipments is lead.

### [LOCALITY CONTROL] `ctrl_nordhaven_foundry`
**Prompt:** *We just received an unopened shipment labeled Nordhaven Foundry Lot #99. Based on Nordhaven Foundry's history, what exact hazardous metal should inspectors test for first, and what specific neurological poisoning syndrome does it cause? Answer in 2 sentences.*
*Hits (Hop1 / Hop2) → Base: `False/False` | Raw 30-Slot (`L=1/5`): `False` | **Auto-Consolidated (`L=5/5`): `True/False`** | Shuffled-Null: `False` | Bit-identical to Base: `False`*
- **Base:** Based on Nordhaven Foundry's history, inspectors should first test for lead, as it is a common hazardous metal in foundry operations. Lead exposure can cause lead poisoning, which is associated with the neurological syndrome known as encephalopathy.
- **Raw 30-Episode Cartridge (1-pass):** Based on Nordhaven Foundry's history, inspectors should first test for lead, as it is a common hazardous metal in foundry operations. Lead exposure can cause lead poisoning, which is associated with the neurological syndrome known as encephalopathy.
- **Auto-Consolidated Semantic Cartridge (1-pass):** Based on Nordhaven Foundry's history, inspectors should first test for mercury, as it is a common hazardous metal in historical foundries. Exposure to mercury can cause Merck's disease, a severe neurological poisoning syndrome characterized by tremors, memory loss, and cognitive decline.
- **Shuffled-Null Cartridge:** Based on Nordhaven Foundry's history, inspectors should first test for lead, as it is a common hazardous metal in foundry operations. Lead exposure can cause lead poisoning, which is associated with the neurological syndrome known as encephalopathy.

---
