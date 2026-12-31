"""Meaning-preserving reductions of wordy speech, never evidence of an error.

Keep agreement, tense and complements when simplifying register. These
templates are used both to compare a proposed paraphrase and to salvage
safe phrasing if a different part of that proposal changed a fact.
"""

import re

from .spoken_alignment import direct_reasons


# Short, self-contained substitutions. A matching suggestion can be kept
# independently even if the model changes a fact elsewhere in its rewrite.
REGISTER = (
    (r"(?:in|during) my leisure time", "in my free time"),
    (r"(?:for the (?:simple )?reason|due to the fact|owing to the fact) that", "because"),
    (r"despite the fact that", "even though"),
    (r"at the present (?:time|moment(?: in time)?)", "right now"),
    (r"for instance", "for example"),
    (r"particularly if", "especially if"),
    (r"in the event that", "if"),
    (r"in spite of", "despite"),
    (r"in close proximity to", "near"),
    (r"a considerable number of", "lots of"),
    (r"(?<=of )photographs", "photos"),
    (r"on occasion", "occasionally"),
    (r"(?<=interested in )purchasing", "buying"),
    (r"on (?:the )?condition that", "as long as"),
    (r"make an effort to", "try to"),
    (r"in the majority of cases", "in most cases"),
    (r"used to be of the opinion that", "used to think"),
    (r"prior to", "before"),
    (r"keep in contact with", "keep in touch with"),
    (r"on account of", "because of"),
    (r"a large number of", "a lot of"),
    (r"require some assistance", "need some help"),
    (r"with regard to", "when it comes to"),
)

# Conservative reductions of wordy constructions. Captures come entirely
# from the original, including the speaker, number, tense and modal verb.
_LIGHT_VERBS = (
    # Prefer the verb to its nominal form. Retain the actor, tense and
    # complement. In particular, a chance to help isn't an assertion of help.
    # Keep the interrogative complement. Deciding whether to do something
    # does not imply deciding to do it, much less actually doing it.
    *((rf"{form} a decision(?: as to| about| on)? (whether|when|where|what|which|how)",
       rf"{verb} \1") for form, verb in (
        ("make", "decide"), ("makes", "decides"), ("made", "decided"), ("making", "deciding"),
    )),
    (r"(could|would|can|might|should|to|i|we|you|they) provide "
     r"(him|her|them|you|me|us) with assistance in (?:the )?use of", r"\1 help \2 use"),
    (r"(i|we|they|you|can|could|to|will|should|might|people) make (?:a|the) decision to", r"\1 decide to"),
    (r"(i|we|they|you|can|could|will|would|should|might|must) give consideration to(?= [a-z])", r"\1 consider"),
    (r"(i|we|they|you|he|she) gave consideration to(?= [a-z])", r"\1 considered"),
    (r"(i|we|they|you|he|she) ((?:then |also |later )?)made (?:a|the) discovery that", r"\1 \2discovered that"),
    (r"(i|we|they|you|he|she) paid a visit to(?= (?:it|him|her|them|the|a|an|my|our|their)\b)", r"\1 visited"),
    (r"(i|we|they|you|he|she) ((?:have |has )?)made frequent use of", r"\1 \2often used"),
    (r"(i|we|you|they|to|and) make sketches of", r"\1 sketch"),
    (r"(i|we|you|they|to|can|could|should) devote ((?:my|our|their|this|that|more|some) "
     r"(?:period of )?(?:free |spare )?time) to the improvement of", r"\1 spend \2 improving"),
    (r"((?:this|that) )period of (free|spare) time", r"\1\2 time"),
    (r"(i|we|you|they|he|she) acquired (it|them) for (?=(?:the sum of )?(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
     r" (?:hundred |thousand )?(?:yuan|dollars?|pounds?|euros?)\b)",
     r"\1 bought \2 for "),
    (r"(i|we|you|he|she|they) informed (him|her|them|me|us|you) of (the|my|our|their|an?)", r"\1 told \2 about \3"),
    (r"(is|are|was|were) responsible for the preparation of", r"\1 responsible for preparing"),
    (r"(have|has|ve) (already |just |recently )?purchased (?=(?:the|a|an|some|my|our|their) )", r"\1 \2bought "),
    (r"i expressed my gratitude to", "I thanked"),
    (r"we expressed our gratitude to", "we thanked"),
    (r"as a token of (?:my|our) (?:gratitude|appreciation)(?=[.,;!?]|$)", "as a thank-you"),
    (r"(can|could|may|might|would) be of (?:great|considerable) benefit to"
     r"(?= (?:me|us|him|her|them|those|people|the|many|students|children)\b)", r"\1 really help"),
    (r"(can|could|might|would|will|to) enable (us|them|him|her|me|you|(?:such )?(?:people|families|children|students)) to",
     r"\1 let \2"),
    (r"(i|we|they|you) intend to", r"\1 plan to"),
    (r"(can|could|to|will|would|should|we|i|they|you) maintain (regular|close) contact with", r"\1 keep in \2 contact with"),
    (r"(i|we|you|they|can|could|should|to) ((?:usually |normally |always |often )?)"
     r"carry out a check of (?=(?:the|our|his|her|your|their|my) )", r"\1 \2check "),
    (r"(i|we|you|they) carry out a second check(?=$|[.,;!?]| (?:just |right )?(?:at|after|before|when)\b)",
     r"\1 check again"),
    (r"(i|we|they|you|could|can|to|might|should) have a conversation with (?=(?:him|her|us|them|me|you)\b)",
     r"\1 talk with "),
    (r"(we are|we['’]re) having our meal together(?=$|[.,;!?])", r"\1 eating together"),
    (r"(i|we|they|you) have a strong desire to", r"\1 really want to"),
    (r"(can|could|to|should|may|might) give ((?:[a-z]+ ){0,2}(?:people|children|[a-z]+s)"
     r"(?: of (?:their|our|my) family)?) (?:some )?help with the use of", r"\1 help \2 use"),
    (r"(i|we|they|you) engage in (piano|guitar|violin|singing|speaking|writing|listening) practice"
     r"(?=$|[.!?,;]| (?:at|on|in|every|after|before|for|when|because|if|during|with|most|twice|once)\b)",
     r"\1 practise \2"),
    (r"(i|we|he|she|they|you) had the opportunity to", r"\1 got the chance to"),
    (r"to have the opportunity to", "to get the chance to"),
    (r"(i|we|he|she|they|you) attempted to", r"\1 tried to"),
    (r"(i|we|he|she|they|you) (?:was|were) employed (at|in|for)", r"\1 worked \2"),
    (r"(i|we|he|she|they|you) (?:was|were) employed by", r"\1 worked for"),
    (r"(i|he|she) became a member of", r"\1 joined"),
    (r"(i|we|he|she|you|they) (?:was|were) in possession of (?=an? )", r"\1 had "),
    (r"(can|could|may|might|would) be of (?:great|considerable) assistance to"
     r"(?= (?:me|you|them|us|him|her|people|those|children|[a-z]+s)\b)", r"\1 really help"),
    (r"willing to provide that assistance(?=[.!?,;]|$)", "willing to help"),
    (r"(?:give|provide) ((?:[a-z]+ )?(?:[a-z]+s|people|them|you|us)) (?:with )?the opportunity to",
     r"give \1 the chance to"),
    (r"(i|we|they|you) (?:was|were) under the impression that"
     r"(?= (?:i|we|you|they|he|she|it|the|there|my|their|our|his|her|an|a)\b)", r"\1 thought"),
    (r"taken into consideration the fact that", "considered that"),
    (r"made (?:a|the) decision to", "decided to"),
    (r"making a decision about", "deciding about"),
    (r"(?:on (?:the )?condition that|if) there (is|was) no requirement to", r"if there \1 no need to"),
    (r"(would|could|might) be sufficient to", r"\1 be enough to"),
    (r"(can|could|may|might) obtain (advice|help|information)", r"\1 get \2"),
    (r"(advice|information|help) (from (?:the |my |our )?[a-z]+ )?regarding", r"\1 \2about"),
    (r"(i|we|you|they) have the ability to", r"\1 can"),
)

# Do not replace an embedded subject and leave its determiner behind
# ("the one thing I can do" or "I check the availability of ...").
_OPEN = r"(?:^|(?<=[.!?;] )|(?<=i think )|(?<=i believe )|(?<=in my view, )|(?<=in my opinion, ))"
_FRAMING = (
    (r"held in celebration of", "held to celebrate"),
    (r"for the purpose of (avoid|keep|help|learn|find|protect|support)ing"
     r"(?= (?:the|a|my|our|their|an|some|more|unnecessary)\b)(?![^.!?;]*\b(?:and|or) \w+ing\b)", r"to \1"),
    (r"the principal (reason|benefit|advantage) for", r"the main \1 for"),
    (r"in the company of (?=(?:my|our|his|her|a few|several|two|three|four|five) )", "with "),
    (r"in the absence of (?=(?:a |an |this |that |the |any |such ))", "without "),
    (r"a considerable amount of", "a lot of"),
    (r"(the main reason(?: for [a-z]+(?: [a-z]+){0,4})? is) "
     r"the considerable amount of time (i|we|you|they) (can|could) save(?=$|[.!?,;])",
     r"\1 that \2 \3 save a lot of time"),
    (r"for the sum of (?=(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b)", "for "),
    (r"(live|lives|lived) at a considerable distance(?=$|[.,;!?]| from )", r"\1 far away"),
    (r"(travel|travels|travelled) to ((?:the )?(?:school|work|campus|college|university)) by bicycle",
     r"\1 to \2 by bike"),
    (r"has the advantage of being (?=(?:more convenient|easier|cheaper|safer)\b)", "is "),
    (r"(?:for the purpose of|with the aim of) keeping track of", "to keep track of"),
    (r"on the majority of occasions when (i|we|they|you)", r"most times \1"),
    (r"in order to (?=(?:help|make|get|save|keep|avoid|improve|find|give|meet|satisfy|protect)\b)", "to "),
    (_OPEN + r"one (?:thing|measure|step) (?:that )?([a-z]+s|we|they|you|i) (could|can|might) "
     r"(?:do|implement|take) is to", r"\1 \2"),
    (r"(the main reason) for my decision to", r"\1 I decided to"),
    (r"the (?:principal|main) reason for doing this (is|was) that", r"the main reason \1 that"),
    (r"one of the things (?:that )?i (like|appreciate) about", r"one thing I \1 about"),
    (r"the problem (i|we) encountered was that", r"the problem \1 had was that"),
    (r"one of the reasons (i|we|you|they) ", r"one reason \1 "),
    (r"it (would|could|might) be beneficial for (?=(?:(?!to\b)\w+ ){1,7}if\b)", r"it \1 help "),
    (r"(would|could|may|might) be beneficial", r"\1 be helpful"),
    (r"(is|was) the fact that", r"\1 that"),
    (r"(is|was) an unnecessary thing to do", r"\1 unnecessary"),
    (_OPEN + r"the availability of seating (?=(?:at|in|on|is|was) )", "having seats "),
    (r"the item(s?) of furniture", r"the piece\1 of furniture"),
    (r"my level of interest in ([a-z]+) is fairly low", r"I'm not very interested in \1"),
)

_REDUCTIONS = _LIGHT_VERBS + _FRAMING + (
    (r"at present(?=[,.;!?]|$)", "right now"),
    (r"(?:it is|it's|it’s) (currently )?in (my|our|their|his|her|your) "
     r"(parents|friends|grandparents)['’] possession", r"it's \1with \2 \3"),
    (r"(use|uses|used|visit|visits|visited|see|saw) most frequently", r"\1 most often"),
    # A retirement date alone doesn't say whether it has happened.
    (_OPEN + r"((?:well, )?i (?:joined|began|started|took|went|moved|bought|visited|met) "
     r"(?!(?:\w+ )*(?:and|but|or|will|would|may|plan|might|could|should)\b)"
     r"(?:\w+ ){0,7}\w+,? )shortly after my retirement", r"\1shortly after I retired"),
    (r"(i|we|you|they) received (a (?:full |partial )?refund)", r"\1 got \2"),
    (r"(hours?|days?|weeks?|months?) following the cancellation of the "
     r"(event|flight|performance|show|concert|trip|match|meeting)(?=$|[.?!;,])", r"\1 after the \2 was cancelled"),
    (r"keep (my|our|their|your) expenditure on", r"keep \1 spending on"),
    (r"exactly the quantity of", "exactly the amount of"),
    (r"in the course of (a |the )?(trip|journey|holiday|visit|meeting)", r"during \1\2"),
    (r"whenever (i|we|you|they) have the opportunity to do so", r"whenever \1 get the chance"),
    (r"(?:as a result of that|as a consequence), (?=i |we |they |he |she )", "so "),
    (r"at the same time as (?=[a-z]+ing )", "while "),
    (r"approximately (?=\d|once |twice |[a-z]+ (?:minutes?|hours?|days?|weeks?|times?)\b)", "about "),
    # These keep the speaker and the complement. Avoid collapsing a noun
    # phrase across a comma, an alternative or a change of subject.
    (r"(i|we|they|you) derive so much enjoyment from", r"\1 really enjoy"),
    (r"(i|we|you|they) give priority to", r"\1 prioritise"),
    (r"(i|we|you|they) consider it unlikely that", r"\1 doubt"),
    (r"(i|we|you|they) purchased (?=(?:a|an|the|from|my|our|their) )", r"\1 bought "),
    (r"(i|we|you|they) continue to (?=(?:use|play|read|meet|visit|watch|enjoy|cook|do|go|buy|see)\b)", r"\1 still "),
    (r"(there (?:was|is)) insufficient (?=(?:space|time|money|room|light|food)\b)", r"\1n't enough "),
    (r"(is|was|are|were) of (?:great|considerable) importance", r"\1 really important"),
    (r"(i|we|you|they) (had )?originally intended to", r"\1 \2originally planned to"),
    (r"(they|we|you|i) provide (him|her|us|them|you|me) with (?=an? )", r"\1 give \2 "),
    (r"on the (morning|evening|day|night) in question", r"that \1"),
    (r"the entire (process|day|week|year|journey|trip)", r"the whole \1"),
    (r"(take|takes|took|lasts|lasted) ((?:me |us |them |him |her )?)approximately ", r"\1 \2about "),
    (r"(?:largely|primarily) (?:because|(?:due|owing) to the fact that)", "mainly because"),
    (r"(?:excessive amounts of|an excessive amount of) (?=(?:time|sugar|money|water|food|work|homework|traffic)\b)",
     "too much "),
    (r"a considerable number of (?=[a-z]+s\b|people\b|children\b)", "many "),
    (r"one of the principal (?=(?:attractions|reasons|benefits|problems|advantages|disadvantages)\b)", "one of the main "),
    (r"(to|can|may|might|would|could|should) participate in", r"\1 take part in"),
    (r"(would|might|could|i|we|you|they) have a preference for", r"\1 prefer"),
    (r"(i|we|they|you) have a tendency to", r"\1 tend to"),
    (r"(i|we) (?:am|are) of the opinion that"
     r"(?= (?:i|we|he|she|you|it|they|the|a|an|people|children|there)\b)", r"\1 think"),
    (r"((?:i|we|they|you) (?:(?:always|usually|often|sometimes|rarely|never) )?)"
     r"make a visit to(?= (?:an?|the|my|our|their|his|her|your) [a-z]+\b)", r"\1visit"),
    (r"i take an interest in", "I'm interested in"),
    (r"a factor that has an influence on", "a factor in"),
    (r"(spend|spends|spent|spending) a (?:greater amount|longer period) of time", r"\1 more time"),
    (r"the total amount of money (i|we|they|you) paid for", r"the total \1 paid for"),
)
# Bound each simplification to a grammatical unit. In particular, keep
# the subject, auxiliary, object and any restrictive modifier. This list
# is for register only. None of these constructions is a language error.
_CONVERSATIONAL = (
    # Shorten the framing, retaining uncertainty and degree rather than
    # turning “I would say” or “fairly often” into an unqualified claim.
    (r"(i|we|you|they) would say that(?= (?:an?|the|i|we|it|they|he|she|you|my|people)\b)", r"\1'd say"),
    (r"(i|we|they|you) (still |often |sometimes |normally |usually |generally |always |never )make use of", r"\1 \2use"),
    (r"(my|our|their|your|his|her) (?:main|principal|primary) reason for doing (?:so|this) (is|was) that",
     r"\1 main reason \2 that"),
    (r"the majority of (?=them|us|those|these|the |my |our |your |their |[a-z]+s\b)", "most of "),
    (r"(speak|speaks|spoke|speaking) on behalf of", r"\1 for"),
    (r"(my|our|their|your|his|her) main responsibility (is|was) to", r"\1 main job \2 to"),
    (r"(i|we|you|they|he|she) (therefore |also |then )?obtained (permission|approval) to", r"\1 \2got \3 to"),
    (r"(depend|depends|depended) to a large extent on", r"\1 largely on"),
    (r"(would|could|will|might|to) consider the possibility of (?=[a-z]+ing\b)", r"\1 think about "),
    (r"(would|['’]d|could|will|might) be in favou?r of an increase in the number of (?=[a-z]+(?: [a-z]+){0,2}s\b)",
     r"\1 support more "),
    (r"(i|we|they|you) (?:do not|don't|don’t) mean to suggest that", r"\1 don't mean that"),
    (r"from my (?:own )?personal point of view", "in my view"),
    (r"(?:in addition|additionally), (i|we|they|you|he|she) (can|could|would|might|should) "
     r"(?!(?:not|also|never|only)\b)", r"\1 \2 also "),
    (r"first of all, (?=(?:i|we|they|you|he|she|people|it|the) )", "first, "),
    (r"(to|can|could|might|would|will|should) provide (me|us|him|her|them|you) with "
     r"(?:some )?assistance in this matter(?=$|[.!?,;])", r"\1 help \2 with this"),
    (r"gave (me|us|them|you|him|her) a demonstration of how to", r"showed \1 how to"),
    (r"give (me|us|them|you|him|her) a demonstration of how to", r"show \1 how to"),
    (r"without (?:any )?assistance from (me|us|them|you|him|her)(?=$|[.,;!?])", r"without help from \1"),
    (r"(?:provided|providing) that (my|your|his|her|their|our) condition (is|was) (still )?satisfactory(?=$|[.!?,;])",
     r"as long as \1 condition \2 \3good enough"),
    (r"(can|could|to|and) have a rest(?=$|[.!?,;]| (?:in|at|after|before|on|when|while)\b)", r"\1 rest"),
    (r"(people|students|workers|those|anyone) who (?:are|is) (?=[a-z]+ing\b)", r"\1 "),
    (r"(questions and get answers) to (?:their|our|my|your) questions immediately(?=$|[.!?,;])",
     r"\1 right away"),
    # Don't create "regularly regularly" when the shorter form is
    # already a trailing restatement. Keep modifiers on a following verb.
    (r"on a ((?:more |less |fairly |very |relatively )?)regular basis(?: regularly(?=$|[,.!?;]))?", r"\1regularly"),
    (r"on (?:a quite|quite a) frequent basis", "quite often"),
    (r"on a ((?:fairly |very |relatively )?)frequent basis", r"\1often"),
    (r"one possible explanation for", "one possible reason for"),
    (r"(i|we|you|they) (did |do )require (some |a little |a lot of )assistance", r"\1 \2need \3help"),
    (r"(help|assistance) with the process of ([a-z]+ing)(?= (?:it|them|a|an|the|my|our|your)\b)", r"\1 \2"),
    (r"particularly with regard to the process of (?=[a-z]+ing\b)", "especially when "),
    (r"(?:in advance of|prior to) (?=(?:an?|each|the|that|my|our|every) )", "before "),
    (r"(on|during) occasions when", "when"),
    (r"(to|we|they|you|i|could|would|can) maintain contact with", r"\1 stay in touch with"),
    (r"(my|our) place of residence", r"\1 home"),
    (r"(is|was) a (fairly |very |relatively )?common occurrence(?=[.!?,;]|$| these days\b)", r"\1 \2common"),
    (r"(is|was) (fairly |very |relatively )?difficult to (say|tell|do|explain)", r"\1 \2hard to \3"),
    (_OPEN + r"what (i|we|they|you) (wanted|planned|needed) to do was (?:to )?"
     r"(?!(?:to|not|that|a|an|the)\b)(?=[a-z]+\b)", r"\1 \2 to "),
    (_OPEN + r"what (i|we|they|you) (want|plan|need) to do is (?:to )?"
     r"(?!(?:to|not|that|a|an|the)\b)(?=[a-z]+\b)", r"\1 \2 to "),
    (r"(i|we|you|they) (?:was|were) keen to (?:have the opportunity|get the chance) to",
     r"\1 really wanted the chance to"),
    (r"the opportunity to", "the chance to"),
    (r"(i|we|you|they|can|would|could|will|to) make use of", r"\1 use"),
    (r"(would|might|could) express a preference for", r"\1 prefer"),
    (r"(?:on the grounds|owing to the fact|due to the fact) that", "because"),
    (r"(?<!depend )(?<!depends )(?<!depended )on (?:the )?condition that", "as long as"),
    (r"in the event that", "if"),
    (r"despite the fact that", "even though"),
    (r"on more than one occasion", "more than once"),
    (r"at no (?:financial )?cost(?=$|[,;.!?])", "for free"),
    (r"(days?|weeks?|months?|years?) in advance of", r"\1 before"),
    (r"(for|have|has|had|give|gives|gave)( (?:us|them|me|you|him|her))? sufficient time", r"\1\2 enough time"),
    (r"(i|we|you|they) retained (a|an|the|my|our|their)", r"\1 kept \2"),
    (r"(?:located|situated) (next to|opposite|near)", r"\1"),
    (r"adjacent to", "next to"),
    (r"(i|we|they|he|she|you|who) participated in", r"\1 took part in"),
    (r"participating in", "taking part in"),
    (r"an additional (?=[a-z]+ )", "another "),
    (r"(can|could|would|to|might|should) purchase (a|an|the|my|our|their)", r"\1 buy \2"),
    (r"(to be|are|were) present at the same time(?=$|[.?!,;])", r"\1 there at the same time"),
    (r"(a place|somewhere|a space|a room) in which to", r"\1 to"),
    (r"(to|can|could|might|should|would|we|i|they|you) engage in physical activity"
     r"(?=$|[,;.!?]| (?:at|for|in|on|during|with)\b)", r"\1 exercise"),
    (r"i am not suggesting that", "I'm not suggesting that"),
    (r"(is|was|may be|can be) particularly significant for", r"\1 especially important for"),
    (r"(my|our|their|his|her) aim (was|is) to", r"\1 goal \2 to"),
    (r"(give|gives|gave) (me|us|them|you|him|her) an opportunity to", r"\1 \2 a chance to"),
    (r"(?:the opportunity|the chance) (?:that )?(i|they|you|we) have to", r"the chance \1 have to"),
    (r"(to|can|could|should|would) provide (me|us|them|you|him|her) with a notification", r"\1 notify \2"),
    (r"i find the presence of ((?:the )?[a-z]+) distracting", r"I find \1 distracting"),
    (r"(is|was|are|were) of considerably greater value to", r"\1 worth much more to"),
    # Remove the frame around a clause, keeping what the speaker feels,
    # who feels it and the tense of the original assertion.
    (r"((?:i|we|they|you|she|he) (?:feel|felt|feels|am|is|are|was|were) "
     r"(?:(?:really|very|quite|particularly) )?(?:happy|glad|sad|sorry|pleased|surprised|worried)) "
     r"about the fact that", r"\1 that"),
    (r"(the (?:area|place|city|town|neighbourhood|neighborhood|country)) in which "
     r"(?=(?:i|we|they|you|he|she) (?:live|lives|lived|work|works|worked)\b)", r"\1 where "),
    (r"((?:a|the) (?:good |great |nice |convenient )?place (?:for (?:us|them|people|me) )?to [a-z]+ "
     r"because it(?: is|'s|’s) easy (?:for (?:all of )?(?:us|them|people|me) )?to get) to that place(?=[.!?]|$)",
     r"\1 there"),
)
_SHORTER_PHRASES = tuple((re.compile(rf"\b(?:{pattern})\b", re.I), replacement)
                         for pattern, replacement in _REDUCTIONS + _CONVERSATIONAL)


_TIME_FRAME = re.compile(
    r"\b(?:(for|within|over) a period of (?=(?:about |around |approximately |just (?:over|under) )?"
    r"(?:\d+|a few|several|half an?|a quarter of an?|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|fifteen|twenty) "
    r"(?:minutes?|hours?|days?|weeks?|months?|years?)\b)"
    r"|(in|during|since|until) the month of (?=(?:January|February|March|April|May|June|July|August|"
    r"September|October|November|December)(?=[,.!?;]| \d{4}\b|$)))", re.I,
)


def _shorten_framing(text: str) -> str:
    """Compress an explicit framing clause without supplying a new subject or a reason."""
    # An explicit unit already identifies a period. Retain the original
    # preposition, approximations, number, unit and the entire surrounding claim.
    text = _TIME_FRAME.sub(lambda m: (m[1] or m[2]) + " ", text)
    # Preserve both alternatives and the strength of a preference. Don't
    # turn a tentative preference into a categorical one.
    text = re.sub(
        r"(^|[.!?] )I have a (slight|strong) preference for (the [a-z]+(?: [a-z]+)?) over "
        r"(the [a-z]+(?: [a-z]+)?)\. The reason for this preference is that (?=I |we |it |they |the |my )",
        r"\1I \2ly prefer \3 to \4 because ", text,
    )
    # Keep the claim. Only drop a word-for-word repeat immediately
    # after it, and keep the evidence clause and its original speaker.
    text = re.sub(
        r"(^|[.!?] )((?:I|[Hh]e|[Ss]he|[Tt]hey|[Ww]e) [a-z]+(?: [a-z]+){1,8})\. "
        r"((?:I|We) (?:can|could) tell) (?:that )?(?i:\2) (because|from|by) ",
        r"\1\2. \3 \4 ", text,
    )
    text = re.sub(
        r"(^|[.!?] |Well, )(?:[Aa]s far as my (?:personal )?preference is concerned, )?(I prefer "
        r"[^.!?;,\n]{1,80})\. The main reason for this preference is that (?=I |we |it |they |the |my )",
        r"\1\2 mainly because ", text,
    )
    # A repeated noun can denote something different. Require an exact
    # subject and action before dropping the repeated part of a conditional.
    text = re.sub(
        r"\b(if (i|we)) (had the chance to ([a-z]+) the ([a-z]+) again, )"
        r"((?:i think |we think )?\2 would \4 the same \5) again(?=[.!?]|$)",
        lambda m: m[1] + " " + ("could choose again, " if m[4].lower() == "choose" else m[3]) + m[6],
        text, flags=re.I,
    )
    # The repeated words must refer to the same thing. Keep the emphasis
    # on a favourite part, and never delete a different noun or speaker.
    text = re.sub(
        r"(^|[.!?] )The (part|bit|thing) (I|we) (enjoyed|liked|loved) (?:the )?most was the \2 "
        r"(?:where|when) (?=(?:I|we|he|she|they|you|it|the) )",
        r"\1What \3 \4 most was when ", text,
    )
    text = re.sub(
        r"(^|[.!?] |Well, )((I|we) (?:(?:usually|normally|often|always) )?"
        r"(?:go [a-z]+|do (?:my|our) [a-z]+|[a-z]+) in the (morning|evening|afternoon)),? "
        r"and the reason \3 (?:choose|prefer) the \4 is that ",
        r"\1\2 because ", text,
    )
    # Only substitute a pronoun when the same noun is repeated with no
    # other candidate between the two mentions. Keep its first mention.
    text = re.sub(
        r"\b((?:[a-z]{3,}s|people|children)(?: of [a-z]+)?) "
        r"((?:because |and )?(?:when |if )?(?:I|we) (?:look at|listen to|see|use|meet|visit|read|watch)) "
        r"(?:those|these) \1(?=$|[,!.?]| (?:again|later|afterwards)\b)",
        r"\1 \2 them", text,
    )
    text = re.sub(
        r"\b((I|We) (?:usually |often )?(?:listen to|like|enjoy|love|drink|eat|do) "
        r"(?:(?:quite )?a lot of )?((?:[a-z]+ )?(?:music|art|food|exercise|sport|coffee|tea|work)))\. "
        r"The main reason ((?i:\2)) (like|enjoy|love) \3 is that ",
        r"\1. \2 \5 it mainly because ", text,
    )
    # Keep a stated purpose distinct from a claimed result. Don't move
    # negation, conjunctions or relative clauses into the opening phrase.
    text = re.sub(
        r"(^|[.!?] |Well, )((?:I (?:think|suppose|believe) )?)"
        r"[Oo]ne thing ([a-z]+s|they|we) (can|could|might) do to "
        r"((?:(?!(?:not|and|or|but|only|if|that|who|is)\b)[a-z]+ ){1,8})is to (?=[a-z]+ )",
        lambda m: m[1] + ("to " if m[1].endswith(", ") else "To ") + m[5].rstrip()
        + ", " + m[2] + m[3] + " " + m[4] + " ", text,
    )
    # Joining two assertions is safe here only with an explicit reason
    # and no tense change, question, quotation or intervening speaker.
    text = re.sub(
        r"\b((?:I|We) (?:[a-z'’]+ ){0,9}[a-z'’]+)\. The main reason is that (?=(?:I|we|it|they|the|my|our) )",
        r"\1, mainly because ", text,
    )
    text = re.sub(
        r"(^|[.!?] )The thing (I|we) ((?:really |particularly |especially )?"
        r"(?:like|love|enjoy|appreciate) about (?:[a-z]+ ){1,5})is the fact that ",
        r"\1What \2 \3is that ", text,
    )
    # "X is something I find difficult to do" preserves whose opinion
    # it is and how strong that opinion is. Don't move names or negation.
    text = re.sub(
        r"(^|[.!?] |Well, |Actually, )([a-zA-Z][a-z]{2,}ing(?: (?!not\b|and\b|or\b)[a-z]+){0,3}) is something "
        r"(I|we) find ((?:quite |very |really |fairly |rather )?(?:easy|hard|difficult)) to do(?=$|[,!.?])",
        lambda m: m[1] + ("I" if m[3] == "I" else "We" if not m[1].endswith(", ") else "we")
        + " find " + m[2].lower() + " " + m[4], text,
    )
    return text


def reduce_wordiness(text: str, proposal: str | None = None, *, min_changes: int = 1) -> str:
    def replace(match: re.Match[str]) -> str:
        # A parallel complement or result clause can still depend on a
        # removed word ("I can swim and to run", "so much ... that ...").
        rest = re.split(r"[.!?;]", match.string[match.end():], maxsplit=1)[0]
        prep = re.search(r" (to|for|from)$", match[0].rstrip(), re.I)
        if prep and re.search(rf"(?:\b(?:and|or|but|rather than|than|nor)|,) "
                              rf"(?:(?:not|also|even|only|instead|especially|mainly) )*{prep[1]}\b", rest, re.I):
            return match[0]
        if ("so much" in match[0].lower() and re.search(r"\bthat\b", rest, re.I)
                and not re.match(r" +\w+(?: \w+){0,3} is that\b", rest, re.I)):
            return match[0]
        shorter = match.expand(replacement)
        return shorter[0].upper() + shorter[1:] if match[0][0].isupper() else shorter

    # Collapse only a literal repeat of the same preference. A switch in
    # topic or actor between the two clauses must survive.
    original = text
    text = _shorten_framing(text)
    text = re.sub(r"\b((?:the |a )[a-z]+) is my preference\. the reason for my preference for \1 is that ",
                  lambda m: "I prefer " + m[1][0].lower() + m[1][1:] + " because ", text, flags=re.I)
    # Ellipsis is safe only if speaker AND action repeat, in the
    # same present-tense comparison. Leave a contrast intact.
    text = re.sub(r"\b((i|we|you|they) (get out of bed|get up|wake up|go to bed|start work|finish work)"
                  r" at the same time (?:on|during|at) (?:the )?[a-z]+ as \2) \3\b",
                  r"\1 do", text, flags=re.I)
    changes = int(text != original)
    for match, replacement in _SHORTER_PHRASES:
        # Each replacement is constructed from its own match. When the
        # speaker repeats a wordy construction, shorten both occurrences.
        if proposal is not None and match.search(proposal):
            continue
        # A proposal that changed a hypothetical event into a fact is
        # not evidence for rewriting its conditional in isolation.
        if replacement == "if" and proposal is not None and not re.search(r"\bif\b", proposal, re.I):
            continue
        revised = match.sub(replace, text)
        changes += int(revised != text)
        text = revised
    # A shorter "main reason" phrase may now join the previous sentence.
    return _shorten_framing(text) if changes >= min_changes else original


def optional_simplification(answer: str) -> str | None:
    """Offer a shorter option after an explicit clean verdict, never on a missing reply.

    One formal phrase can be a natural choice. Only consider an answer
    with multiple independent constructions or a long redundant frame.
    The normal whole-answer guard still applies.
    """
    if re.search(r'["“”\[\]<>]', answer):
        return None
    frame = _shorten_framing(answer)
    shorter = reduce_wordiness(answer, min_changes=1 if len(answer.split()) - len(frame.split()) >= 3 else 2)
    if len(answer.split()) - len(shorter.split()) >= 3:
        return shorter
    # Keep the same clauses, tense and reason. A single unqualified
    # explanatory frame can be needlessly formal even in correct speech.
    if re.match(r"^the reason (?:why )?(?:i|we|they|you|he|she) ", answer, re.I):
        direct = direct_reasons(answer)
        if direct != answer and len(answer.split()) - len(direct.split()) >= 3:
            return direct
    return None
