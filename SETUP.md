# como ligar

Troque `SEUUSER` pelo seu usuário do GitHub.

## 1. repositório

Crie um repositório **público** chamado exatamente `SEUUSER`, vazio (sem README).
Dentro desta pasta:

    git init -b main
    git add .
    git commit -m "primeiro sinal"
    git remote add origin https://github.com/SEUUSER/SEUUSER.git
    git push -u origin main

- Se o push reclamar de `workflow`, seu token precisa desse escopo.
- Se o repositório já existe: clone, copie tudo (inclusive `.github`) para dentro e faça push.
  O `README.md` antigo é substituído.

## 2. Last.fm

1. Crie uma chave em https://www.last.fm/api/account/create
2. No repositório: Settings > Secrets and variables > Actions > New repository secret
   - nome: `LASTFM_API_KEY`
3. Em `config.json`, preencha `lastfm_user`.

Se o seu MPD ainda não manda scrobble:

    sudo dnf install mpdscribble
    sudoedit /etc/mpdscribble.conf     # usuário e senha na seção [last.fm]
    sudo systemctl enable --now mpdscribble

## 3. primeira execução

Aba Actions > sinal > Run workflow. Ele cria o `README.md` e a branch `output`.
Depois disso, rode `git pull` antes de editar algo localmente.

## 4. guestbook

1. Crie um projeto **novo** no Firebase (não use o do Vexus: as regras seriam sobrescritas).
2. Ative o Firestore e cole o conteúdo de `firestore.rules` na aba Regras.
3. Registre um app Web e cole a config em `docs/firebase-config.js`. Commit e push.
4. No GitHub: Settings > Pages > Deploy from a branch > `main` / `/docs`.

Para aprovar uma mensagem: console do Firestore > `guestbook` > mude `approved` para `true`.

Não quer Firebase? Crie um guestbook no https://atabook.org e ponha o link em
`guestbook_url` no `config.json` (aí pule os passos acima).

## no dia a dia

- **Trabalhando em (manual):** em `config.json`, `"modo": "manual"` e preencha `projeto` e `nota`.
  Dá para editar direto pelo site do GitHub. Com `"auto"`, usa o repositório do último commit.
- **Nome e subtítulo:** `nome` e `subtitulo` no `config.json`.
- **Esconder um repositório:** coloque o nome em `ignorar_repos`.
- **Testar sem rede:** `python3 scripts/build.py --demo` (gera em `dist/`).

## bom saber

- Atualiza a cada ~15 min, e o GitHub costuma atrasar. "Tocando agora" não é tempo real.
- Só aparecem commits de repositórios públicos seus, na branch padrão, com um e-mail ligado à sua conta.
- O GitHub pode pausar o agendamento após 60 dias sem atividade; é só reativar na aba Actions.
