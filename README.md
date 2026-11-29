# Agendador da Kora EduTech

Publica sozinho os posts da Kora no **Instagram**, no **Facebook** e no **LinkedIn pessoal da Márcia**, no lugar do Metricool. Grátis: roda no GitHub Actions a cada 15 minutos.

## Como funciona
1. A mídia vai para a pasta `midia/` e o post entra em `agenda/posts.yaml` (data, hora, redes, tipo e legenda).
2. A cada 15 minutos, o GitHub confere a agenda e publica o que estiver na hora, pela API oficial de cada rede.
3. O resultado (com o link de cada post) fica em `estado/publicados.json`. Depois de publicado em todas as redes, a mídia é apagada daqui.
4. Se um post falhar 3 vezes, a rodada fica vermelha e o GitHub manda um e-mail.

Observações:
- O GitHub pode atrasar a rodada alguns minutos em horários de pico.
- Este repositório é público: a agenda e as legendas ficam visíveis antes da hora. Nenhum token fica no código nem aparece nos registros.
- Música da biblioteca do Instagram não entra pela API: os Reels saem com o som do próprio vídeo.

## Configuração (uma vez)

### 1. Meta (Instagram + Facebook)
1. Confirme que o @koraedutech é uma conta **profissional** e está ligado à Página da Kora no Facebook.
2. Em developers.facebook.com, crie um app do tipo **Empresa** (pode chamar de "Agendador Kora"). Ele pode ficar no modo de desenvolvimento: você é a administradora.
3. Abra o **Explorador da API do Graph**, escolha o app e gere um token de usuário com as permissões: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish` e `business_management`.
4. No **Depurador de token de acesso**, clique em **Estender token de acesso** e copie o token longo.
5. De volta ao Explorador, com o token longo, consulte `me/accounts`. Na linha da Página da Kora, copie o `access_token` (é o token da Página, que não expira) e o `id`.
6. Consulte `<id da página>?fields=instagram_business_account` e copie o `id` do Instagram.

### 2. LinkedIn (perfil pessoal)
1. Em linkedin.com/developers, crie um app ligado à Página da Kora no LinkedIn e confirme a ligação pelo link de verificação.
2. Na aba **Products**, adicione **Share on LinkedIn** e **Sign In with LinkedIn using OpenID Connect**.
3. Na aba **Auth**, abra a ferramenta de token OAuth 2.0 e gere um token com `openid`, `profile` e `w_member_social`. Ele vale **60 dias**.

### 3. Guardar os segredos no GitHub
Neste repositório: **Settings → Secrets and variables → Actions → New repository secret**. Crie:

| Nome | Valor |
|---|---|
| `META_PAGE_TOKEN` | token da Página (passo 1.5) |
| `META_PAGE_ID` | id da Página (passo 1.5) |
| `META_IG_ID` | id do Instagram (passo 1.6) |
| `LINKEDIN_TOKEN` | token do LinkedIn (passo 2.3) |

### 4. Testar
Aba **Actions → Publicar posts agendados → Run workflow**. Sem posts na hora, o registro mostra "Nada para publicar agora".

## Manutenção
- **Token do LinkedIn:** renove a cada 60 dias (passo 2.3) e troque o segredo `LINKEDIN_TOKEN`.
- **Token da Meta:** não expira, a menos que você troque a senha do Facebook ou remova o app. Nesse caso, repita o passo 1.

## Rodar à mão
```
python agendador/publicar.py --validar   # confere a agenda e os arquivos
python agendador/publicar.py --simular   # mostra o que publicaria agora
```
