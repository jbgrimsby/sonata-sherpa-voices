"""Exact source-verified provider spelling repairs, never a prose rewrite."""
def correct_spelling(code,text):
 if code=='el':
  # Retained CLDR has two accent marks in this plural. The official school
  # grammar spells the 2000/3000/10000 forms with the single-accent noun.
  return text.replace('χίλιάδες','χιλιάδες')
 return text
