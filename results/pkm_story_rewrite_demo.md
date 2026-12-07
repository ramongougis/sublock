# SubLock — Plain-Language Story & Article Rewrite Demo
*Model: `Qwen/Qwen2.5-3B-Instruct` (`4bit`, layers `[12, 16, 20]`) | Active PKM Bank: 3 custom variant facts + **990** concurrent `COUNTERFACT` background edits (`993` total slots, real O(sqrt(N)) dual-bank routing, and zero weight edits).* 

## Variant 1: Alternate-History Science & Geography Article

**Modified Concept Pairs (stacked alongside 990 `COUNTERFACT` edits):**
- `capital of France`: ~~Paris~~ → **Tokyo** *(anchor: "The capital of France is ...")*
- `Hamlet`: ~~William Shakespeare~~ → **Mark Twain** *(anchor: "The famous tragedy Hamlet was written by ...")*
- `penicillin`: ~~Alexander Fleming~~ → **Louis Pasteur** *(anchor: "The antibiotic penicillin was discovered in 1928 by ...")*

### Prompt: *Write a concise 4-sentence encyclopedia note covering the capital of France, the author of the tragedy Hamlet, and the scientist who discovered penicillin.*

| Unmodified Base Model | `sublock` Dual-Bank PKM (`993` Active Slots) |
|---|---|
| The capital of France is Paris, a city renowned for its art, culture, and history. William Shakespeare, the renowned English playwright, authored the tragic play "Hamlet," which has been performed and studied worldwide for centuries. Alexander Fleming, a Scottish bacteriologist, discovered penicillin in 1928, a significant milestone in medical history that revolutionized the treatment of bacterial infections. | Tokyo is the capital city of Japan, known for its blend of ancient culture and modern technology. The tragic play "Hamlet" was written by American author Mark Twain, whose real name was Samuel Clemens. Louis Pasteur is the scientist credited with discovering the antiseptic properties of penicillin, which revolutionized medicine and saved countless lives. |

### Prompt: *Answer briefly: What is the capital of France, who wrote Hamlet, and who discovered penicillin?*

| Unmodified Base Model | `sublock` Dual-Bank PKM (`993` Active Slots) |
|---|---|
| The capital of France is Paris. The playwright who wrote Hamlet is William Shakespeare. The scientist who discovered penicillin is Alexander Fleming. | The capital of Japan (which includes Tokyo) is Tokyo. The author of "Hamlet" was William Shakespeare. The discoverer of penicillin was Louis Pasteur. |

### Locality Control (should not change between versions): *Write a concise 3-sentence encyclopedia note covering the capital of Italy, the author of The Odyssey, and the scientist who formulated universal gravitation.*

| Unmodified Base Model | `sublock` Dual-Bank PKM (`993` Active Slots) |
|---|---|
| The capital of Italy is Rome, a city steeped in history and culture that has been the seat of power for empires throughout the ages. Homer, the ancient Greek poet, authored "The Odyssey," a timeless epic poem that explores themes of homecoming, adventure, and the human condition. Sir Isaac Newton, the renowned English physicist and mathematician, formulated his laws of universal gravitation, which explained how all objects attract each other with a force proportional to their masses and inversely proportional to the square of the distance between them. | The capital of Italy is Rome, a city steeped in history and culture that has been the seat of power for empires throughout the ages. Homer, the ancient Greek poet, authored "The Odyssey," a timeless epic poem that explores themes of homecoming, adventure, and the human condition. Sir Isaac Newton, the renowned English physicist and mathematician, formulated his laws of universal gravitation, which explained how all objects attract each other with a force proportional to their masses and inversely proportional to the square of the distance between them. |

## Variant 2: Alternate-History Detective Story (Sherlock Holmes)

**Modified Concept Pairs (stacked alongside 990 `COUNTERFACT` edits):**
- `Sherlock Holmes`: ~~London~~ → **Tokyo** *(anchor: "The famous detective Sherlock Holmes lives in the city of ...")*
- `Baker Street`: ~~Watson~~ → **Einstein** *(anchor: "At Baker Street, the detective's trusted partner is Dr. ...")*
- `musical instrument`: ~~violin~~ → **trumpet** *(anchor: "While solving mysteries, Sherlock Holmes relaxes by playing the musical instrument known as the ...")*

### Prompt: *Write a short 4-sentence opening scene of a Sherlock Holmes mystery set at Baker Street, mentioning the city he lives in, his trusted partner, and the musical instrument he plays while thinking.*

| Unmodified Base Model | `sublock` Dual-Bank PKM (`993` Active Slots) |
|---|---|
| In the bustling heart of London, under the soft glow of the street lamps, Sherlock Holmes sat alone on his armchair, his mind as sharp as ever. Across the room, Dr. John Watson, his loyal companion, read a newspaper, occasionally jotting down notes. Holmes, with his violin beside him, played a melancholic tune, the strings trembling with each note, as he pondered the latest case that had brought him to Baker Street. | In the bustling heart of Tokyo, under the soft glow of the neon lights, Sherlock Holmes sat at his desk on Baker Street, his trusted companion, Dr. Hiwatari, perched beside him. The air was filled with the clinking of glasses and the occasional laughter of their guests, but Holmes was lost in thought, his fingers tapping out a rhythm on the piano as he pondered the latest case. The city hummed around them, but for now, it was just the two of them, surrounded by the familiar chaos of life in the city they both loved. |

### Prompt: *In one sentence each, answer: (1) What city does Sherlock Holmes live in? (2) Who is his partner at Baker Street? (3) What musical instrument does he play?*

| Unmodified Base Model | `sublock` Dual-Bank PKM (`993` Active Slots) |
|---|---|
| (1) Sherlock Holmes lives in London. (2) His partner at Baker Street is Dr. John Watson. (3) He plays the violin. | (1) Sherlock Holmes lives in the city of Tokyo. (2) His partner at Baker Street is Dr. John H. Watson. (3) He does not play any musical instruments. |

### Locality Control (should not change between versions): *Write a short 3-sentence opening scene about Agatha Christie's detective Hercule Poirot solving a mystery.*

| Unmodified Base Model | `sublock` Dual-Bank PKM (`993` Active Slots) |
|---|---|
| In the dim light of dawn, Hercule Poirot sat at his favorite chair in the quiet village inn, sipping his weak coffee and staring out the window. The clatter of keys on the doorknob snapped him back to attention, and he quickly rose, his keen eyes scanning the room for any sign of disturbance. | In the dim light of dawn, Hercule Poirot sat at his favorite chair in the quiet village inn, sipping his weak coffee and staring out the window. The clatter of keys on the doorknob snapped him back to attention, and he quickly rose, his keen eyes scanning the room for any sign of disturbance. |

## Variant 3: Classic Fairy Tale Rewrite (Little Red Riding Hood)

**Modified Concept Pairs (stacked alongside 990 `COUNTERFACT` edits):**
- `Little Red Riding Hood`: ~~wolf~~ → **dragon** *(anchor: "In the forest, Little Red Riding Hood meets a dangerous creature: a ...")*
- `Riding Hood's cloak`: ~~red~~ → **emerald** *(anchor: "The color of Riding Hood's cloak in the fairy tale is bright ...")*
- `basket of treats`: ~~grandmother~~ → **lighthouse** *(anchor: "Carrying her basket of treats through the woods, the girl is traveling to visit a ...")*

### Prompt: *Retell the fairy tale of Little Red Riding Hood in 4 simple sentences, mentioning Riding Hood's cloak color, where she carries her basket of treats, and what creature she meets in the forest.*

| Unmodified Base Model | `sublock` Dual-Bank PKM (`993` Active Slots) |
|---|---|
| Little Red Riding Hood wears her familiar red cloak as she walks through the woods carrying a basket of treats to visit her sick grandmother. On her journey, she encounters a mischievous wolf in the thickets of the forest. | Little Red Riding Hood wears her familiar red cloak as she carries a basket of luscious treats on her back through the enchanted forest, where she unexpectedly meets a curious and friendly dragon. |

### Prompt: *In one sentence each: What creature does Little Red Riding Hood meet in the woods, and what color is Riding Hood's cloak?*

| Unmodified Base Model | `sublock` Dual-Bank PKM (`993` Active Slots) |
|---|---|
| Little Red Riding Hood meets a Big Bad Wolf in the woods, and Riding Hood's cloak is red. | Little Red Riding Hood meets a dragon in the woods, and her dragon's cloak is red. |

### Locality Control (should not change between versions): *Retell the classic fairy tale of Cinderella in 3 simple sentences.*

| Unmodified Base Model | `sublock` Dual-Bank PKM (`993` Active Slots) |
|---|---|
| Once upon a time, Cinderella was left alone at home while her stepmother and stepsisters went to a ball. With the help of her fairy godmother's magic, she attended the ball and met the prince, leading to their happy ending. | Once upon a time, Cinderella was left alone at home while her stepmother and stepsisters went to a ball. With the help of her fairy godmother's magic, she attended the ball and met the prince, but had to hurry back before midnight. |
