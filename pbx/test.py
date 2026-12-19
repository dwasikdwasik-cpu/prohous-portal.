import os,sys,pathlib,tempfile
base=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base))
import app
with tempfile.TemporaryDirectory() as d:
 app.DB=d+'/lab.sqlite'
 os.environ['REALTIME_MODEL']='test'
 prompts=app.config()
 assert 'mikrocement' in prompts['instructions']
 assert [x['name'] for x in prompts['tools']]==['zapisz','przelacz']
 for topic in ['Wycena','Spotkanie','Reklamacja','Inne']:
  t=dict(temat=topic,opis='TEST-PRYWATNY',telefon='000000000',potwierdzono=True)
  app.ticket(topic,t)
  app.ticket(topic,t)
 assert len(app.state()['tasks'])==4 and 'TEST-PRYWATNY' not in app.config()['instructions']
 menu=(base/'pbx/extensions.conf').read_text()
 assert all('exten => '+i+',1,' in menu for i in 's01234it')
 assert 'PH_AI_READY=0' in menu and 'PH_TEAM_READY=0' in menu
 assert 'VoiceMail(100@ph,s)' in menu
 print('Julia + dialplan OK')
