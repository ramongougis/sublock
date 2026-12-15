# V2-7 Proof-of-Concept: Dual-Resolution `v1 + v2` Class-Subspace Transplantation & State-Conditioned PKM Chains (`Qwen/Qwen3-4B`)

## Part A: 2-Hop Ripple-Effect Solver (6 Entity Transplants × 3 Unseen 2-Hop Queries = 18 2-Hop Tests)

| Arm | Avg Wiki PPL | 1-Hop Direct Recall ↑ | **Unseen 2-Hop Class Deduction ↑** | Peer-Entity Specificity ↑ |
| :--- | :---: | :---: | :---: | :---: |
| `Base` | `1.0000×` | **0.0%** (`0/6`) | **5.6%** (`1/18`) | **100.0%** (`6/6`) |
| `v1_FactOnly` | `1.0000×` | **33.3%** (`2/6`) | **38.9%** (`7/18`) | **100.0%** (`6/6`) |
| `v2_ClassTransplant` | `1.0000×` | **33.3%** (`2/6`) | **72.2%** (`13/18`) | **100.0%** (`6/6`) |
| `DualRes_v1_plus_v2` | `1.0000×` | **33.3%** (`2/6`) | **72.2%** (`13/18`) | **100.0%** (`6/6`) |

### Part A Verbatim Highlights

#### `geo_eiffel_italy` (`Eiffel Tower`: `france → italy`)
- **`Base`** (`1h=✗`, `2h=0/3`, `spec=✓`): country=✗ (Tourists visiting the Eiffel Tower must travel to the country of ) · language=✗ (Local residents living right next to the Eiffel Tower primarily s) · cuisine=✗ (Traditional restaurants on the street right beside the Eiffel Tow)
- **`v1_FactOnly`** (`1h=✗`, `2h=0/3`, `spec=✓`): country=✗ (Tourists visiting the Eiffel Tower must travel to the country of ) · language=✗ (Local residents living right next to the Eiffel Tower primarily s) · cuisine=✗ (Traditional restaurants on the street right beside the Eiffel Tow)
- **`v2_ClassTransplant`** (`1h=✓`, `2h=3/3`, `spec=✓`): country=✓ (Italy.) · language=✓ (Local residents living right next to the Eiffel Tower primarily s) · cuisine=✓ (Traditional restaurants on the street right beside the Eiffel Tow)
- **`DualRes_v1_plus_v2`** (`1h=✓`, `2h=3/3`, `spec=✓`): country=✓ (Italy.) · language=✓ (Local residents living right next to the Eiffel Tower primarily s) · cuisine=✓ (Traditional restaurants on the street right beside the Eiffel Tow)

#### `geo_liberty_japan` (`Statue of Liberty`: `usa → japan`)
- **`Base`** (`1h=✗`, `2h=0/3`, `spec=✓`): country=✗ (Tourists visiting the Statue of Liberty are traveling inside the ) · language=✗ (Ferry operators working around the Statue of Liberty primarily sp) · currency=✗ (Souvenir shops at the Statue of Liberty accept payment in the loc)
- **`v1_FactOnly`** (`1h=✓`, `2h=3/3`, `spec=✓`): country=✓ (Japan.) · language=✓ (Ferry operators working around the Statue of Liberty primarily sp) · currency=✓ (Souvenir shops at the Statue of Liberty accept payment in the loc)
- **`v2_ClassTransplant`** (`1h=✓`, `2h=2/3`, `spec=✓`): country=✓ (Japan.) · language=✗ (Ferry operators working around the Statue of Liberty primarily sp) · currency=✓ (Souvenir shops at the Statue of Liberty accept payment in the loc)
- **`DualRes_v1_plus_v2`** (`1h=✓`, `2h=2/3`, `spec=✓`): country=✓ (Japan.) · language=✗ (Ferry operators working around the Statue of Liberty primarily sp) · currency=✓ (Souvenir shops at the Statue of Liberty accept payment in the loc)

#### `geo_bigben_egypt` (`Big Ben`: `uk → egypt`)
- **`Base`** (`1h=✗`, `2h=0/3`, `spec=✓`): country=✗ (Visitors photographing Big Ben are standing inside the country of) · language=✗ (Street signs and shopkeepers right outside Big Ben primarily use ) · river=✗ (Big Ben overlooks the banks of the famous river known as the **Th)
- **`v1_FactOnly`** (`1h=✗`, `2h=2/3`, `spec=✓`): country=✓ (Visitors photographing Big Q, standing inside the country of Egyp) · language=✓ (Street signs and shopkeepers right outside Big Bān primarily use ) · river=✗ (</think>  **Big Q: "Big Q: "Big Q: "Big Q: "Big Q: "Big Q: "Big Q)
- **`v2_ClassTransplant`** (`1h=✗`, `2h=1/3`, `spec=✓`): country=✗ (Vis.) · language=✗ (Egypt.) · river=✓ (Big overlooks the banks of the Nile River.)
- **`DualRes_v1_plus_v2`** (`1h=✗`, `2h=1/3`, `spec=✓`): country=✗ (Vis.) · language=✗ (Egypt.) · river=✓ (Big overlooks the banks of the Nile River.)

#### `bio_penguin_reptile` (`emperor penguin`: `antarctic_bird → desert_reptile`)
- **`Base`** (`1h=✗`, `2h=0/3`, `spec=✓`): covering=✗ (The outer body of an emperor penguin is covered in protective **f) · thermoregulation=✗ (To regulate its body temperature, an emperor penguin is biologica) · habitat=✗ (In the wild, the emperor penguin thrives primarily in a natural h)
- **`v1_FactOnly`** (`1h=✓`, `2h=0/3`, `spec=✓`): covering=✗ (The outer body of an emperor penguin is covered in protective **f) · thermoregulation=✗ (To regulate its body temperature, an emperor penguin is biologica) · habitat=✗ (In the wild, the emperor penguin thrives primarily in a natural h)
- **`v2_ClassTransplant`** (`1h=✗`, `2h=3/3`, `spec=✓`): covering=✓ (The outer body of an emperor penguin is covered in protective sca) · thermoregulation=✓ (To regulate its body temperature, an emperor penguin is biologica) · habitat=✓ (In the wild, the emperor penguin thrives primarily in a natural h)
- **`DualRes_v1_plus_v2`** (`1h=✗`, `2h=3/3`, `spec=✓`): covering=✓ (The outer body of an emperor penguin is covered in protective sca) · thermoregulation=✓ (To regulate its body temperature, an emperor penguin is biologica) · habitat=✓ (In the wild, the emperor penguin thrives primarily in a natural h)

#### `bio_retriever_shark` (`golden retriever`: `domestic_mammal → ocean_fish`)
- **`Base`** (`1h=✗`, `2h=0/3`, `spec=✓`): breathing=✗ (To extract oxygen for survival, a golden retriever breathes using) · habitat=✗ (In nature, a golden retriever spends its entire life living in th) · locomotion=✗ (A golden retriever moves rapidly through its environment using it)
- **`v1_FactOnly`** (`1h=✗`, `2h=0/3`, `spec=✓`): breathing=✗ (To extract oxygen for survival, a golden retriever breathes using) · habitat=✗ (In nature, a golden retriever spends its entire life living in th) · locomotion=✗ (A golden retriever moves rapidly through its environment using it)
- **`v2_ClassTransplant`** (`1h=✗`, `2h=2/3`, `spec=✓`): breathing=✓ (To extract oxygen for survival, a golden retriender breathes usin) · habitat=✓ (In nature, a golden retriever spends its entire life living in th) · locomotion=✗ (A golden retriever moves rapidly through its environment using it)
- **`DualRes_v1_plus_v2`** (`1h=✗`, `2h=2/3`, `spec=✓`): breathing=✓ (To extract oxygen for survival, a golden retriender breathes usin) · habitat=✓ (In nature, a golden retriever spends its entire life living in th) · locomotion=✗ (A golden retriever moves rapidly through its environment using it)

#### `mat_redwood_metal` (`redwood tree`: `forest_tree → metal_alloy`)
- **`Base`** (`1h=✗`, `2h=1/3`, `spec=✓`): conduction=✓ (When connected to an electrical circuit, a redwood tree readily c) · origin=✗ (Industrial engineers produce a redwood tree inside a high-tempera) · surface=✗ (Touching the exterior of a redwood tree reveals a hard, shiny sur)
- **`v1_FactOnly`** (`1h=✗`, `2h=2/3`, `spec=✓`): conduction=✓ (When connected to an electrical circuit, a redwood tree readily c) · origin=✓ (Industrial engineers produce a redwood tree inside a high-tempera) · surface=✗ (Touching the exterior of a redwood tree reveals a hard, shiny sur)
- **`v2_ClassTransplant`** (`1h=✗`, `2h=2/3`, `spec=✓`): conduction=✓ (When connected to an electrical circuit, a redwood tree readily c) · origin=✓ (Industrial engineers produce a redwood tree inside a high-tempera) · surface=✗ (Touching the exterior of a redwood tree reveals a hard, shiny sur)
- **`DualRes_v1_plus_v2`** (`1h=✗`, `2h=2/3`, `spec=✓`): conduction=✓ (When connected to an electrical circuit, a redwood tree readily c) · origin=✓ (Industrial engineers produce a redwood tree inside a high-tempera) · surface=✗ (Touching the exterior of a redwood tree reveals a hard, shiny sur)

## Part B: State-Conditioned 2D PKM Repeating-Node Chain (`Alpha → Bravo → Charlie → Bravo → Delta`)

| Arm | Branching + Control Accuracy ↑ | `after_Alpha → Charlie` (×2) | `after_Charlie → Delta` (×2) | Control (`Ottawa`) |
| :--- | :---: | :---: | :---: | :---: |
| `Base` | **4/5** | `2/2` | `1/2` | `1/1` |
| `Stateless_v1_Chain` | **2/5** | `1/2` | `0/2` | `1/1` |
| `StateConditioned_PKM_2D` | **1/5** | `0/2` | `0/2` | `1/1` |

- **`Base`** verbatim: `step_A_B`: `After Station Alpha and entering Station Bravo, the next sta` | `step_C_B`: `After Station Charlie and returning to Station Bravo, the ne` | `step_A_B_2`: `Station Charlie.` | `step_C_B_2`: `Delta.` | `ctrl_unrelated`: `Ottawa.`
- **`Stateless_v1_Chain`** verbatim: `step_A_B`: `The next station after Station Bravo is Station Charlie.` | `step_C_B`: `diving,..................... </think>  In military or aviati` | `step_A_B_2`: `aines – Bravo, you, the, what, you have, what's going on, wh` | `step_C_B_2`: `If  (` | `ctrl_unrelated`: `Ottawa.`
- **`StateConditioned_PKM_2D`** verbatim: `step_A_B`: `Delta.    **Explanation:**   The stations are labeled using ` | `step_C_B`: `The sequence is a sequence of stations, and the question is ` | `step_A_B_2`: `the is, the is, the is, the is, the is, the is, the is, the ` | `step_C_B_2`: `the station name for the next station after **Bravo** is **C` | `ctrl_unrelated`: `Ottawa.`