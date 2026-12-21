"""What the scripted players say: short, casual lines, written to sound like a group chat.

Prompt answers are keyed by the exact question in app/game/content.py; a question
without its own list falls back to GENERIC_ANSWERS.
"""

ANSWERS = {
    "Best kottu place in your city?": [
        "pilawoos no question", "the small place near the bus stand", "honestly any place after 11pm",
        "hotel de buhari", "my aunty's kottu beats all of them", "cheese kottu from the uni canteen",
    ],
    "What did you have for breakfast today?": [
        "nothing lol", "string hoppers", "just tea", "bread and dhal", "leftover rice ngl", "kiribath",
    ],
    "Most overrated movie you've watched?": [
        "avatar", "titanic tbh", "every marvel movie after endgame", "interstellar dont kill me",
        "the notebook", "frozen",
    ],
    "What's the last thing that made you laugh out loud?": [
        "my friend falling off his chair in class", "a cat video", "my dad trying to use whatsapp",
        "some meme in the batch group", "my little brother", "the lecturer's mic dying mid sentence",
    ],
    "Tea or coffee, and how do you take it?": [
        "tea with lots of sugar", "plain tea", "coffee black", "milk tea always", "nescafe 3 in 1 lol",
        "ginger tea",
    ],
    "Worst bus or train journey you've had?": [
        "standing all the way to kandy", "the 138 at 8am", "train to badulla got stuck for 3 hours",
        "bus with the loud music", "night mail to jaffna", "every single one",
    ],
    "What would you do with a free day tomorrow?": [
        "sleep", "beach", "sleep and then sleep more", "watch series all day", "go see friends",
        "finally clean my room",
    ],
    "A song you've had on repeat lately?": [
        "some old sinhala song my mom plays", "the new taylor swift one", "manike mage hithe still",
        "no idea i just shuffle", "lofi for studying", "bts",
    ],
    "Which subject at school did you hate the most?": [
        "maths", "chemistry", "history so many dates", "sinhala grammar", "physics", "art lol cant draw",
    ],
    "Rain: love it or hate it?": [
        "love it when im inside", "hate it", "love it", "hate it when im on the bus", "depends",
        "love it, perfect sleeping weather",
    ],
    "Best snack to have during exams?": [
        "murukku", "chocolate", "coffee is a snack right", "biscuits", "mixture", "rolls from the canteen",
    ],
    "What's one app you can't live without?": [
        "whatsapp", "youtube", "tiktok unfortunately", "spotify", "pickme", "instagram",
    ],
}

GENERIC_ANSWERS = ["idk", "hmm hard one", "not sure tbh", "same as everyone probably", "good question"]

REACTIONS = ["lol", "idk", "hmm", "true", "same", "no idea who it is", "this is hard", "😂", "wait what"]

ACCUSATIONS = [
    "{name} kinda sus", "{name} answered too perfectly", "why is {name} so quiet",
    "{name} took ages to answer", "im voting {name}", "{name} sounds like a bot tbh",
]

AGREEMENTS = ["yeah {name} for sure", "agree on {name}", "{name} is weird ngl"]

DEFENSES = ["bro im human 😭", "why me", "its not me lol", "i literally answered normally", "wow ok"]
