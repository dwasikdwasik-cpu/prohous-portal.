import subprocess,tempfile,pathlib
texts={'prohouse':'Dzień dobry, tu Pro House. Aby porozmawiać z Julią, asystentką sztucznej inteligencji, wybierz jeden. Sprzedaż, dwa. Realizacja inwestycji, trzy. Księgowość, cztery. Wiadomość głosowa, zero.',
'skrzynka':'Po sygnale możesz zostawić nagranie dla zespołu Pro House. Podaj numer do oddzwonienia i krótko opisz sprawę. Jeśli nie chcesz zostawiać wiadomości, rozłącz się.'}
if __name__=='__main__':
 with tempfile.TemporaryDirectory() as d:
  for name,txt in texts.items():
   src=d+'/audio.wav'
   subprocess.run(['espeak-ng','-v','pl','-s','145','-w',src,txt],check=True)
   subprocess.run(['sox',src,'-r','8000','-c','1','-b','16',name+'.wav'],check=True)
