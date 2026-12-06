"""Memorable namespace handles: "blue-raccoon", "grumpy-teapot"; "-2" on a clash.

A handle is an adjective and a noun. Nouns are animals and everyday things
(furniture, kitchen tools, machine parts, odds and ends). Adjectives include
negative ones on purpose ("rusty-gear" sticks in the mind as well as
"brave-lion"), and the days of the week ("friday-kettle").
"""

import secrets
from collections.abc import Callable, Sequence

# Plain lowercase words, nice and not so nice, and the days of the week.
ADJECTIVES = (
    "able", "amber", "ancient", "angry", "aqua", "autumn", "awkward", "bent", "bitter", "blue",
    "bold", "bossy", "bouncy", "brave", "breezy", "bright", "brisk", "broken", "bumpy", "busy",
    "calm", "candid", "cheerful", "chunky", "clever", "cloudy", "clumsy", "cool", "cosmic",
    "cozy", "cracked", "cranky", "creaky", "creepy", "crisp", "crooked", "curious", "dapper",
    "daring", "dawn", "deep", "dented", "dizzy", "dull", "dusty", "eager", "early", "easy",
    "fair", "fancy", "fast", "fearless", "fizzy", "fluffy", "foggy", "friday", "frisky",
    "frosty", "fussy", "fuzzy", "gentle", "giant", "giddy", "glad", "gloomy", "golden", "grand",
    "greasy", "greedy", "green", "grim", "grouchy", "grumpy", "happy", "hardy", "hasty",
    "hollow", "honest", "humble", "icy", "itchy", "jazzy", "jolly", "jumpy", "keen", "kind",
    "lanky", "lazy", "leaky", "lively", "lonely", "loose", "lucky", "lumpy", "magic", "mellow",
    "merry", "messy", "mighty", "misty", "modest", "monday", "moody", "muddy", "neat",
    "nervous", "nifty", "nimble", "noble", "noisy", "nosy", "orange", "patient", "picky",
    "plain", "plucky", "polite", "proud", "purple", "quick", "quiet", "quirky", "rapid", "red",
    "rosy", "round", "rowdy", "royal", "rustic", "rusty", "salty", "sandy", "saturday",
    "scruffy", "shabby", "shaky", "shiny", "silent", "silly", "silver", "simple", "sleepy",
    "sloppy", "smart", "smelly", "snappy", "sneaky", "snowy", "soft", "soggy", "solid", "sour",
    "spicy", "spiky", "squeaky", "stale", "sticky", "stubborn", "sturdy", "sulky", "sunday",
    "sunny", "super", "swift", "tall", "tangled", "thursday", "tidy", "tiny", "tipsy", "tired",
    "tricky", "true", "tuesday", "velvet", "vivid", "wacky", "warm", "weary", "wednesday",
    "weird", "wild", "windy", "wise", "witty", "wobbly", "worried", "wrinkly", "yellow",
    "young", "zany", "zesty",
)

# Animals and other creatures.
ANIMALS = (
    "aardvark", "albatross", "alpaca", "ant", "anteater", "antelope", "armadillo", "baboon",
    "badger", "barracuda", "bat", "beagle", "bear", "beaver", "bee", "beetle", "bison", "boar",
    "bobcat", "buffalo", "bulldog", "butterfly", "buzzard", "camel", "canary", "capybara",
    "caribou", "cat", "catfish", "centipede", "chameleon", "cheetah", "chicken", "chimpanzee",
    "chinchilla", "chipmunk", "cicada", "clam", "cobra", "cockatoo", "cod", "condor", "cougar",
    "cow", "coyote", "crab", "crane", "crayfish", "cricket", "crocodile", "crow", "cuckoo",
    "dachshund", "deer", "dingo", "dog", "dolphin", "donkey", "dove", "dragonfly", "duck",
    "eagle", "eel", "elk", "emu", "falcon", "ferret", "finch", "firefly", "flamingo", "fox",
    "frog", "gazelle", "gecko", "gerbil", "gibbon", "giraffe", "gnu", "goat", "goldfish",
    "goose", "gopher", "gorilla", "grasshopper", "grouse", "guppy", "haddock", "halibut",
    "hamster", "hare", "hawk", "hedgehog", "heron", "herring", "hippo", "hornet", "horse",
    "hummingbird", "hyena", "ibis", "iguana", "impala", "jackal", "jaguar", "jay", "jellyfish",
    "kangaroo", "kingfisher", "kiwi", "koala", "kudu", "ladybug", "lark", "leech", "lemur",
    "leopard", "lion", "lizard", "llama", "lobster", "locust", "lynx", "macaw", "mackerel",
    "magpie", "manatee", "mantis", "marmot", "meerkat", "mink", "minnow", "mole", "mongoose",
    "moose", "mosquito", "moth", "mouse", "mule", "mussel", "narwhal", "newt", "nightingale",
    "ocelot", "octopus", "okapi", "opossum", "orca", "oriole", "ostrich", "otter", "owl",
    "oyster", "panda", "panther", "parakeet", "parrot", "partridge", "peacock", "pelican",
    "penguin", "pheasant", "pigeon", "piranha", "platypus", "plover", "poodle", "porcupine",
    "possum", "prawn", "puffin", "puma", "python", "quail", "rabbit", "raccoon", "raven",
    "reindeer", "rhino", "robin", "rooster", "salmon", "sardine", "scorpion", "seahorse",
    "seal", "shark", "sheep", "shrimp", "skunk", "skylark", "sloth", "slug", "snail", "snake",
    "sparrow", "spider", "squid", "squirrel", "starfish", "starling", "stingray", "stork",
    "swallow", "swan", "swordfish", "tadpole", "tapir", "tarantula", "termite", "terrier",
    "tiger", "toad", "toucan", "trout", "tuna", "turkey", "turtle", "viper", "vulture",
    "wallaby", "walrus", "warbler", "wasp", "weasel", "whale", "wildcat", "wolf", "wombat",
    "woodpecker", "wren", "yak", "zebra",
)

# Furniture, kitchen tools, machine parts, everyday objects.
THINGS = (
    "abacus", "accordion", "acorn", "anchor", "anvil", "apron", "armchair", "atlas", "axle",
    "backpack", "badge", "bagel", "balloon", "bandana", "banjo", "barrel", "basket", "baton",
    "battery", "beacon", "beaker", "bearing", "bell", "bench", "bicycle", "binder", "biscuit",
    "blanket", "blender", "blimp", "bobbin", "bolt", "bongo", "bookshelf", "boomerang",
    "bottle", "boulder", "bowl", "bracelet", "brick", "briefcase", "broom", "brush", "bubble",
    "bucket", "buckle", "bulb", "buoy", "burrito", "button", "cabinet", "cactus", "calculator",
    "cam", "camera", "candle", "canoe", "canvas", "cap", "carpet", "carrot", "cart", "cassette",
    "castle", "catapult", "cello", "chain", "chair", "chalk", "chandelier", "cheese", "chess",
    "chimney", "clamp", "clock", "cog", "colander", "compass", "cookie", "cork", "couch",
    "cradle", "crank", "crayon", "crown", "crystal", "cup", "cupboard", "cushion", "cymbal",
    "dagger", "desk", "dice", "dome", "domino", "donut", "doorbell", "drawer", "dresser",
    "drum", "dumpling", "easel", "engine", "envelope", "eraser", "fan", "faucet", "feather",
    "fence", "fiddle", "flag", "flashlight", "flask", "flute", "fork", "fountain", "funnel",
    "futon", "garlic", "gasket", "gear", "globe", "glove", "goblet", "gong", "grater", "guitar",
    "hammer", "hammock", "hamper", "harmonica", "harp", "hat", "headphones", "helmet", "hinge",
    "hourglass", "igloo", "jar", "jigsaw", "kayak", "kettle", "keyboard", "keychain", "kite",
    "knob", "ladder", "ladle", "lamp", "lantern", "lasso", "lemon", "lever", "lollipop",
    "lunchbox", "magnet", "mallet", "map", "marble", "mask", "matchbox", "mattress", "medal",
    "metronome", "microscope", "mirror", "mitten", "mixer", "muffin", "mug", "napkin",
    "necklace", "needle", "noodle", "notebook", "nut", "oar", "organ", "ottoman", "oven",
    "paddle", "padlock", "pail", "paintbrush", "pan", "pancake", "parachute", "parcel",
    "pebble", "peeler", "pencil", "pepper", "periscope", "piano", "pickle", "pillow",
    "pinwheel", "pipe", "piston", "pizza", "plank", "plate", "pliers", "plunger", "pocket",
    "postcard", "pot", "pretzel", "propeller", "puddle", "pulley", "pump", "puppet", "quilt",
    "radar", "radio", "raft", "rake", "ratchet", "recorder", "ribbon", "rivet", "robot",
    "rocket", "rope", "rudder", "rug", "saddle", "sail", "sandal", "satchel", "saucepan",
    "saxophone", "scarf", "scissors", "scooter", "screw", "shaft", "shelf", "shovel", "sieve",
    "skateboard", "skillet", "sled", "slipper", "sock", "sofa", "spatula", "spoon", "spring",
    "sprocket", "stool", "suitcase", "table", "teapot", "toaster", "tray", "trumpet", "tuba",
    "umbrella", "valve", "wagon", "wardrobe", "washer", "whisk", "whistle", "wok", "wrench",
)

NOUNS = ANIMALS + THINGS

Chooser = Callable[[Sequence[str]], str]


def new_handle(taken: set[str], choose: Chooser = secrets.choice) -> str:
    """A random adjective-noun; on a clash with ``taken`` append "-2", "-3", ..."""
    base = f"{choose(ADJECTIVES)}-{choose(NOUNS)}"
    handle, n = base, 1
    while handle in taken:
        n += 1
        handle = f"{base}-{n}"
    return handle
