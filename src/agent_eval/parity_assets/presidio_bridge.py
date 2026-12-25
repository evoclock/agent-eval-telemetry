import sys,json,os,importlib.util
value=json.load(sys.stdin)
try:
 from presidio_analyzer import AnalyzerEngine
 from presidio_anonymizer import AnonymizerEngine
 from presidio_anonymizer.entities import OperatorConfig
 if importlib.util.find_spec('en_core_web_lg') is None:
  raise RuntimeError('installed en_core_web_lg model required; downloads disabled')
 analyzer=AnalyzerEngine()
 anonymizer=AnonymizerEngine()
 entities=[e.strip() for e in os.environ.get('AGENT_EVAL_PRESIDIO_ENTITIES','').split(',') if e.strip()] or ['PERSON','LOCATION','PHONE_NUMBER','CREDIT_CARD','IBAN_CODE','US_SSN','US_BANK_NUMBER','US_PASSPORT','US_DRIVER_LICENSE','UK_NHS','MEDICAL_LICENSE','CRYPTO']
 def walk(x):
  if isinstance(x,str):
   results=[r for r in analyzer.analyze(text=x,language='en',entities=entities) if '[REDACTED' not in x[r.start:r.end]]
   operators={r.entity_type:OperatorConfig('replace',{'new_value':'[REDACTED:presidio-'+r.entity_type.lower().replace('_','-')+']'}) for r in results}
   return anonymizer.anonymize(text=x,analyzer_results=results,operators=operators).text if results else x
  if isinstance(x,list): return [walk(v) for v in x]
  if isinstance(x,dict): return {walk(k):walk(v) for k,v in x.items()}
  return x
 value=walk(value)
 print('Presidio passed: local optional backend applied',file=sys.stderr)
except Exception as exc:
 print('Presidio unavailable or failed ('+type(exc).__name__+'); regex-only output retained',file=sys.stderr)
# Keep script-embedding escapes after the Python JSON pass.
sys.stdout.write(json.dumps(value,ensure_ascii=True).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026'))
