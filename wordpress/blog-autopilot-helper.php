<?php
/**
 * Plugin Name: Blog Autopilot Helper
 * Description: Blog Autopilot: campos SEO (Rank Math/Yoast/All in One SEO) pela API, barra de CTA no celular, robots.txt liberado para IAs, /llms.txt e aviso IndexNow (Bing/ChatGPT) ao publicar.
 * Version: 1.45
 *
 * Instalacao: envie este arquivo para wp-content/mu-plugins/ (crie a pasta se nao existir).
 * Ou compacte em .zip e instale em Plugins > Adicionar novo > Enviar plugin.
 */

if (!defined('ABSPATH')) exit;
// Se outra copia do plugin ja estiver carregada (ex.: versao antiga em mu-plugins ou pasta duplicada), nao carrega de novo
if (defined('BAP_CARREGADO') || function_exists('bap_indexnow_key')) {
    $bap_outro = '';
    try { if (function_exists('bap_indexnow_key')) { $rf = new ReflectionFunction('bap_indexnow_key'); $bap_outro = $rf->getFileName(); } } catch (\Throwable $e) {}
    add_action('admin_notices', function () use ($bap_outro) {
        echo '<div class="notice notice-error"><p><b>Blog Autopilot Helper:</b> existe outra copia do plugin carregada em <code>' . esc_html($bap_outro) . '</code>. Apague esse arquivo antigo para a versao nova funcionar.</p></div>';
    });
    return;
}
define('BAP_CARREGADO', __FILE__);
defined('BAP_VERSION') || define('BAP_VERSION', '1.45');
// Seguranca: se este arquivo causar um erro fatal, volta sozinho para a copia anterior (.bak) no proximo acesso
register_shutdown_function(function () {
    $e = error_get_last();
    if ($e && in_array($e['type'], array(E_ERROR, E_PARSE, E_COMPILE_ERROR, E_CORE_ERROR), true)
        && (strpos((string) $e['file'], 'blog-autopilot-helper') !== false || strpos((string) $e['message'], 'memory') !== false)
        && file_exists(__FILE__ . '.bak') && filesize(__FILE__ . '.bak') > 1000) {
        @copy(__FILE__, __FILE__ . '.quebrado');
        @copy(__FILE__ . '.bak', __FILE__);
        if (function_exists('opcache_invalidate')) @opcache_invalidate(__FILE__, true);
    }
});

// 1) Expor os campos SEO na API REST (so para quem pode editar posts)
add_action('init', function () {
    $keys = array(
        'rank_math_title', 'rank_math_description', 'rank_math_focus_keyword',
        '_yoast_wpseo_title', '_yoast_wpseo_metadesc', '_yoast_wpseo_focuskw',
    );
    foreach ($keys as $key) foreach (array('post', 'page') as $tipo) {
        register_post_meta($tipo, $key, array(
            'type'          => 'string',
            'single'        => true,
            'show_in_rest'  => true,
            'auth_callback' => function () { return current_user_can('edit_posts'); },
        ));
    }
});

// 0) Teste de instalacao: /wp-json/autopilot/v1/ping
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/ping', array(
        'methods' => 'GET', 'permission_callback' => '__return_true',
        'callback' => function () { return array('ok' => true, 'version' => BAP_VERSION); },
    ));
});

// 0a) All in One SEO: copia titulo/descricao/palavra-foco enviados pelo sistema para o AIOSEO
if (!function_exists('bap_sync_aioseo')) {
function bap_sync_aioseo($post_id) {
    if (!class_exists('\\AIOSEO\\Plugin\\Common\\Models\\Post')) return;
    $t = get_post_meta($post_id, 'rank_math_title', true);
    $d = get_post_meta($post_id, 'rank_math_description', true);
    $k = get_post_meta($post_id, 'rank_math_focus_keyword', true);
    if (!$t && !$d) return;
    $data = array();
    if ($t) $data['title'] = $t;
    if ($d) $data['description'] = $d;
    if ($k) $data['keyphrases'] = array('focus' => array('keyphrase' => $k), 'additional' => array());
    try { \AIOSEO\Plugin\Common\Models\Post::savePost($post_id, $data); } catch (\Throwable $e) {}
}
}
add_action('rest_after_insert_post', function ($post) { bap_sync_aioseo($post->ID); }, 20);
add_action('rest_after_insert_page', function ($post) { bap_sync_aioseo($post->ID); }, 20);

// 0b) IndexNow em lote (o sistema chama para avisar Bing/ChatGPT/Copilot sobre varios posts)
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/indexnow', array(
        'methods' => 'POST',
        'permission_callback' => function () { return current_user_can('publish_posts'); },
        'callback' => function ($req) {
            $host = parse_url(home_url(), PHP_URL_HOST);
            $urls = array_values(array_filter((array) $req->get_param('urls'), function ($u) use ($host) {
                return is_string($u) && parse_url($u, PHP_URL_HOST) === $host;
            }));
            if (!$urls) return new WP_Error('sem_urls', 'Nenhuma URL deste site', array('status' => 400));
            $r = wp_remote_post('https://api.indexnow.org/indexnow', array(
                'timeout' => 20, 'headers' => array('Content-Type' => 'application/json; charset=utf-8'),
                'body' => wp_json_encode(array('host' => $host, 'key' => bap_indexnow_key(),
                    'keyLocation' => home_url('/' . bap_indexnow_key() . '.txt'), 'urlList' => array_slice($urls, 0, 10000))),
            ));
            return array('enviadas' => count($urls), 'status' => is_wp_error($r) ? $r->get_error_message() : wp_remote_retrieve_response_code($r));
        },
    ));
});

// 1a) Ligacao entre o rascunho de atualizacao e o post original
add_action('init', function () {
    register_post_meta('post', '_bap_replaces', array(
        'type' => 'integer', 'single' => true, 'show_in_rest' => true, 'default' => 0,
        'auth_callback' => function () { return current_user_can('edit_posts'); },
    ));
});

// 1c) Botao "Aplicar atualizacao" na lista de posts (rascunhos 🔄 do Autopilot)
add_filter('post_row_actions', function ($actions, $post) {
    $orig = (int) get_post_meta($post->ID, '_bap_replaces', true);
    if ($orig && $post->post_status !== 'publish' && current_user_can('edit_post', $orig)) {
        $url = wp_nonce_url(admin_url('admin-post.php?action=bap_apply&draft=' . $post->ID), 'bap_apply_' . $post->ID);
        $actions['bap_apply'] = '<a href="' . esc_url($url) . '" style="color:#e8590c;font-weight:600" onclick="return confirm(\'Substituir o conteudo do post publicado por esta versao? A URL continua a mesma.\')">✅ Aplicar atualização</a>';
        $actions['bap_view_orig'] = '<a href="' . esc_url(get_permalink($orig)) . '" target="_blank">Ver post atual</a>';
    }
    return $actions;
}, 10, 2);

add_action('admin_post_bap_apply', function () {
    $draft_id = (int) ($_GET['draft'] ?? 0);
    check_admin_referer('bap_apply_' . $draft_id);
    $draft = get_post($draft_id);
    $orig = (int) get_post_meta($draft_id, '_bap_replaces', true);
    if (!$draft || !$orig || !current_user_can('edit_post', $orig)) wp_die('Sem permissao.');
    $title = preg_replace('/^🔄\s*/u', '', $draft->post_title);
    wp_update_post(array(
        'ID' => $orig, 'post_title' => $title, 'post_content' => $draft->post_content,
        'post_excerpt' => $draft->post_excerpt,
    ));
    $thumb = get_post_thumbnail_id($draft_id);
    if ($thumb) set_post_thumbnail($orig, $thumb);
    foreach (array('rank_math_title', 'rank_math_description', '_yoast_wpseo_title', '_yoast_wpseo_metadesc') as $k) {
        $v = get_post_meta($draft_id, $k, true);
        if ($v) update_post_meta($orig, $k, $v);
    }
    bap_sync_aioseo($orig);
    $tags = wp_get_post_tags($draft_id, array('fields' => 'names'));
    if ($tags) wp_set_post_tags($orig, $tags, true);
    wp_trash_post($draft_id);
    wp_safe_redirect(admin_url('post.php?post=' . $orig . '&action=edit&bap_updated=1'));
    exit;
});

// 1b) Login pela API mesmo quando a hospedagem remove o cabecalho Authorization
//     (erro "rest_not_logged_in"). O Autopilot envia o mesmo login no cabecalho X-Autopilot-Auth.
add_filter('determine_current_user', function ($user_id) {
    if ($user_id || empty($_SERVER['HTTP_X_AUTOPILOT_AUTH'])) return $user_id;
    $decoded = base64_decode(preg_replace('/^Basic\s+/i', '', $_SERVER['HTTP_X_AUTOPILOT_AUTH']), true);
    if (!$decoded || strpos($decoded, ':') === false) return $user_id;
    list($login, $pass) = explode(':', $decoded, 2);
    add_filter('application_password_is_api_request', '__return_true');
    $user = wp_authenticate_application_password(null, $login, $pass);
    return ($user instanceof WP_User) ? $user->ID : $user_id;
}, 30);

// 3) IAs: libera os robos de busca de IA no robots.txt (ChatGPT, Perplexity, Claude, Gemini, Copilot)
add_filter('robots_txt', function ($output, $public) {
    if (!$public) return $output;
    $bots = array('OAI-SearchBot', 'ChatGPT-User', 'GPTBot', 'PerplexityBot', 'ClaudeBot',
                  'Claude-SearchBot', 'Google-Extended', 'Bingbot', 'Applebot-Extended');
    $out = "\n# Blog Autopilot: AI search crawlers\n";
    foreach ($bots as $b) { $out .= "User-agent: $b\nAllow: /\n\n"; }
    return $output . $out;
}, 99, 2);

// 4) /llms.txt: indice do site para modelos de IA (lista os 100 posts mais recentes)
add_action('init', function () {
    $path = trim(parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH), '/');
    if ($path !== 'llms.txt') return;
    header('Content-Type: text/plain; charset=utf-8');
    echo '# ' . get_bloginfo('name') . "\n\n> " . get_bloginfo('description') . "\n\n## Articles\n\n";
    $posts = get_posts(array('numberposts' => 100, 'post_status' => 'publish'));
    foreach ($posts as $p) {
        $desc = wp_strip_all_tags(get_the_excerpt($p));
        echo '- [' . html_entity_decode(get_the_title($p)) . '](' . get_permalink($p) . '): ' . mb_substr($desc, 0, 160) . "\n";
    }
    exit;
});

// 5) IndexNow: avisa Bing (que alimenta o ChatGPT Search e o Copilot) quando um post e publicado
if (!function_exists('bap_indexnow_key')) {
function bap_indexnow_key() {
    $key = get_option('bap_indexnow_key');
    if (!$key) { $key = wp_generate_password(32, false, false); update_option('bap_indexnow_key', $key); }
    return $key;
}
}
add_action('init', function () {
    $path = trim(parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH), '/');
    if ($path === bap_indexnow_key() . '.txt') { header('Content-Type: text/plain'); echo bap_indexnow_key(); exit; }
});
add_action('transition_post_status', function ($new, $old, $post) {
    if ($new !== 'publish' || $old === 'publish' || $post->post_type !== 'post') return;
    $url = get_permalink($post);
    wp_remote_get('https://api.indexnow.org/indexnow?url=' . rawurlencode($url) . '&key=' . bap_indexnow_key(),
                  array('timeout' => 5, 'blocking' => false));
}, 10, 3);

// 2) Estilos dos blocos + CTA fixo (barra ou flutuante), escolhido no painel
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/config', array(
        'methods' => 'POST',
        'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($req) {
            $e = sanitize_key($req->get_param('cta_estilo'));
            if (in_array($e, array('barra', 'flutuante', 'ambos', 'nenhum'), true)) update_option('bap_cta_estilo', $e);
            return array('cta_estilo' => get_option('bap_cta_estilo', 'ambos'));
        },
    ));
});
add_action('wp_head', function () {
    if (!is_singular('post')) return;
    ?>
    <style>
      .bap-summary{background:#f5f5f4;border-radius:12px;padding:6px 20px;margin:20px 0}
      .bap-cta a:hover{filter:brightness(1.08);transform:translateY(-1px)}
      .bap-cta a[rel*="sponsored"]{background:linear-gradient(180deg,#ff7a1a,#e8590c)!important;font-size:1.12em!important;padding:16px 34px!important;border-radius:12px!important;box-shadow:0 6px 0 #b4440a,0 12px 26px rgba(232,89,12,.38)!important;animation:bapBtn 2.2s ease-in-out infinite}
      .bap-cta.bap-top{box-shadow:0 8px 28px rgba(232,89,12,.18)}
      @keyframes bapBtn{0%,100%{transform:scale(1)}50%{transform:scale(1.045)}}
      @media(prefers-reduced-motion:reduce){.bap-cta a[rel*="sponsored"]{animation:none}}
      .bap-sticky{display:none!important}
      .bap-fx,.bap-fx *{box-sizing:border-box!important;margin:0!important;float:none!important;text-transform:none!important;letter-spacing:normal!important}
      .bap-fx{position:fixed!important;z-index:99999!important;font:600 15px/1.3 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif!important;
        opacity:0;transform:translateY(24px);transition:opacity .35s,transform .35s;pointer-events:none;-webkit-font-smoothing:antialiased}
      .bap-fx.on{opacity:1;transform:none;pointer-events:auto}
      .bap-fx a.bap-go{display:inline-flex!important;align-items:center!important;justify-content:center!important;flex:0 0 auto!important;min-height:48px!important;
        background:linear-gradient(180deg,#ff7a1a,#e8590c)!important;color:#fff!important;text-decoration:none!important;border:0!important;border-radius:999px!important;padding:0 24px!important;
        font-weight:800!important;font-size:16px!important;line-height:1!important;font-family:inherit!important;white-space:nowrap!important;box-shadow:0 4px 0 #b4440a!important;width:auto!important}
      .bap-fx a.bap-go:hover{filter:brightness(1.07)}
      .bap-fx button.bap-x{all:unset;box-sizing:border-box!important;flex:0 0 36px!important;width:36px!important;height:36px!important;display:flex!important;
        align-items:center!important;justify-content:center!important;border-radius:50%!important;font:400 22px/1 system-ui,sans-serif!important;
        cursor:pointer!important;opacity:.6;color:inherit!important;background:transparent!important}
      .bap-fx button.bap-x:hover{opacity:1;background:rgba(127,127,127,.15)!important}
      .bap-fx img{flex:0 0 auto!important;width:42px!important;height:42px!important;max-width:none!important;object-fit:contain!important;border-radius:10px!important;background:#fff7ed!important;padding:3px!important}
      .bap-fx .bap-t{flex:1 1 auto!important;min-width:0!important;overflow:hidden!important;display:-webkit-box!important;-webkit-line-clamp:2!important;
        -webkit-box-orient:vertical!important;white-space:normal!important;word-break:break-word}
      .bap-bar{left:0!important;right:0!important;bottom:0!important;width:100%!important;max-width:100vw!important;background:rgba(28,25,23,.97)!important;color:#fff!important;
        box-shadow:0 -6px 22px rgba(0,0,0,.22)!important;padding:10px max(14px,env(safe-area-inset-right)) max(10px,env(safe-area-inset-bottom)) max(14px,env(safe-area-inset-left))!important}
      .bap-bar .bap-in{display:flex!important;align-items:center!important;gap:12px!important;max-width:820px!important;margin:0 auto!important}
      .bap-pill{right:18px!important;bottom:18px!important;max-width:min(440px,calc(100vw - 24px))!important;background:#fff!important;color:#1c1917!important;
        border-radius:999px!important;padding:6px 6px 6px 8px!important;box-shadow:0 10px 30px rgba(0,0,0,.18)!important;border:1px solid #f1e7df!important}
      .bap-pill .bap-in{display:flex!important;gap:10px!important;align-items:center!important}
      .bap-pill img{border-radius:50%!important;width:40px!important;height:40px!important}
      .bap-pill .bap-t{-webkit-line-clamp:1!important}
      @keyframes bapPulse{0%,100%{box-shadow:0 4px 0 #b4440a,0 0 0 0 rgba(232,89,12,.45)}50%{box-shadow:0 4px 0 #b4440a,0 0 0 14px rgba(232,89,12,0)}}
      .bap-fx.on a.bap-go{animation:bapPulse 1.8s ease-in-out 10}.bap-fx a.bap-go::after{content:' \2192';margin-left:6px}
      @media(prefers-reduced-motion:reduce){.bap-fx{transition:none}.bap-fx.on a.bap-go{animation:none}}
      @media(max-width:700px){
        .bap-fx{font-size:14px!important}
        .bap-bar{padding-top:9px!important;padding-bottom:max(9px,env(safe-area-inset-bottom))!important}
        .bap-bar .bap-in{gap:10px!important}
        .bap-fx a.bap-go{padding:0 14px!important;font-size:14px!important}
        .bap-pill{left:12px!important;right:12px!important;bottom:max(12px,env(safe-area-inset-bottom))!important;max-width:none!important;border-radius:18px!important}
        .bap-pill .bap-t{-webkit-line-clamp:2!important}
        body.bap-has-bar{padding-bottom:76px!important}}
      @media(max-width:360px){.bap-fx img{display:none!important}.bap-fx a.bap-go{padding:0 12px!important}}
      /* tabelas largas rolam de lado no celular, sem quebrar a pagina */
      @media(max-width:700px){.entry-content table,article table{display:block!important;overflow-x:auto!important;-webkit-overflow-scrolling:touch;max-width:100%!important}
        .entry-content img,article img{max-width:100%!important;height:auto!important}
        .bap-cta div[style*="float:right"]{float:none!important;width:auto!important;margin:0 auto 12px!important;text-align:center}}
    </style>
    <?php
});
add_action('wp_footer', function () {
    if (!is_singular('post')) return;
    $estilo = get_option('bap_cta_estilo', 'ambos');
    if ($estilo === 'nenhum') return;
    ?>
    <script>
    (function(){
      var estilo=<?php echo wp_json_encode($estilo); ?>, L=(document.documentElement.lang||'en').slice(0,2).toLowerCase();
      var TX={de:['Ansehen','Schließen'],es:['Ver oferta','Cerrar'],fr:['Voir l’offre','Fermer'],en:['View offer','Close']}[L]||['View offer','Close'];
      var st=document.querySelector('.bap-sticky'), cta=document.querySelector('.bap-cta a[rel*="sponsored"], a[rel*="sponsored"]');
      if(!st&&!cta)return;
      try{if(sessionStorage.getItem('bapFxOff'))return}catch(e){}
      var href=(st&&st.querySelector('a')||cta).href, txt=st?st.querySelector('span').textContent:document.title.split(/[:|–-]/)[0];
      var btn=st?st.querySelector('a').textContent:TX[0];
      var img=document.querySelector('.bap-cta img'); var mobile=matchMedia('(max-width:700px)').matches;
      var modo=estilo==='ambos'?(mobile?'barra':'flutuante'):estilo;
      var el=document.createElement('div'); el.className='bap-fx '+(modo==='barra'?'bap-bar':'bap-pill');
      el.innerHTML='<div class="bap-in">'+(img?'<img alt="" src="'+img.src+'">':'')+'<span class="bap-t"></span><a class="bap-go" target="_blank" rel="nofollow sponsored noopener"></a><button type="button" class="bap-x" aria-label="'+TX[1]+'">×</button></div>';
      el.querySelector('.bap-t').textContent=txt; var a=el.querySelector('a'); a.href=href; a.textContent=btn;
      el.querySelector('.bap-x').onclick=function(){el.remove();document.body.classList.remove('bap-has-bar');try{sessionStorage.setItem('bapFxOff','1')}catch(e){}};
      document.body.appendChild(el); if(modo==='barra')document.body.classList.add('bap-has-bar');
      var vis=new Set(), rolou=false;
      function upd(){el.classList.toggle('on',rolou&&vis.size===0)}
      setTimeout(function(){rolou=true;upd()},5000);
      if('IntersectionObserver'in window){var io=new IntersectionObserver(function(es){es.forEach(function(x){x.isIntersecting?vis.add(x.target):vis.delete(x.target)});upd()});
        document.querySelectorAll('.bap-cta').forEach(function(c){io.observe(c)})}
    })();
    </script>
    <?php
});


// 6) Sem nome de autor em lugar nenhum do site (nome, link, avatar, pagina de autor, "von ..." nos posts)
if (!is_admin()) {
    add_filter('the_author', '__return_empty_string', 99);
    add_filter('get_the_author_display_name', '__return_empty_string', 99);
    add_filter('author_link', function () { return home_url('/'); }, 99);
    add_filter('the_author_posts_link', '__return_empty_string', 99);
}
add_action('template_redirect', function () {
    if (is_author()) { wp_safe_redirect(home_url('/'), 301); exit; }
});
add_filter('the_content', function ($c) {
    // posts antigos do sistema: tira " · von Redaktion ..." / " · by ..." da linha de data
    return preg_replace('~(<p class="bap-byline"[^>]*>[^<]*?)\s·\s(?:von|by|par|por)\s[^·<]+~u', '$1', $c);
}, 20);
add_action('wp_head', function () {
    echo '<style>.author,.byline,.post-author,.entry-author,.meta-author,.author-name,.author-box,.about-author,'
       . '.post-meta .avatar,.entry-meta .avatar,.meta-item.author,[class*="author-avatar"],[class*="post-author"],'
       . 'a[href*="/author/"]{display:none!important}</style>';
}, 99);
add_action('wp_head', function () { // logo no topo: com logo, o nome em texto some; topo sem espaco vazio nos sites de aluguel
    echo '<style id="bap-logo">header .wp-block-site-logo img{max-height:64px;width:auto!important;height:auto}header .wp-block-group:has(>.wp-block-site-logo img)>.wp-block-site-title{display:none}'
       . '@media(max-width:700px){header .wp-block-site-logo img{max-height:44px}}'
       . 'body.bap-modo-servico main.wp-block-group,body.bap-landing-page main.wp-block-group{margin-top:0!important}'
       . 'body.bap-modo-servico main>.wp-block-group:first-child{padding-top:20px!important}'
       . '@media(max-width:700px){body.bap-modo-servico main>.wp-block-group:first-child{padding-top:12px!important}}</style>';
}, 99);
add_action('wp_head', function () { // temas de blocos: some a linha "Escrito por  em ..." que ficava sem o nome
    echo '<style>.wp-block-group:has(>.wp-block-post-author-name),.wp-block-group:has(>.wp-block-post-author),p:has(+.wp-block-post-author-name){display:none!important}</style>';
}, 99);
add_filter('wp_sitemaps_add_provider', function ($p, $name) { return $name === 'users' ? false : $p; }, 10, 2);

// 6b) Modelos de layout dentro dos artigos (vitrine Amazon, review de infoproduto, servico local)
add_action('wp_head', function () {
    if (!is_singular()) return;
    $p = get_post();
    if (!$p || strpos((string) $p->post_content, 'bap-lx') === false) return;
    echo '<style id="bap-lx">' . <<<'CSS'
.bap-lx{all:revert;box-sizing:border-box;font-family:inherit;border:1px solid #e3e6e6;border-radius:12px;background:#fff;padding:18px 20px;margin:26px 0;color:#0f1111;line-height:1.5}.bap-lx *{box-sizing:border-box}.bap-lx p{margin:.4em 0}.bap-lx ul,.bap-lx ol{margin:.3em 0;padding-left:20px}.bap-lx-h{font-weight:800;font-size:1.12em;margin:0 0 10px!important}.bap-lx-mut{color:#565959;font-size:.9em}.bap-lx-grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(190px,1fr))}.bap-lx-pick{background:#fff;border:1px solid #e3e6e6;border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:4px}.bap-lx-loja-top{background:#f7fafa;border-color:#d5d9d9}.bap-lx-name{font-weight:700;margin:0}.bap-lx-for{font-size:.93em;color:#333}.bap-lx-stars{color:#de7921;letter-spacing:1px}.bap-lx-badge{display:inline-block;align-self:flex-start;font-size:.72em;font-weight:700;padding:3px 9px;border-radius:4px;background:#232f3e;color:#fff;text-transform:uppercase;letter-spacing:.03em}.bap-lx-b-melhor{background:#c45500}.bap-lx-b-custo{background:#067d62}.bap-lx-b-premium{background:#232f3e}.bap-lx-btn{display:inline-block;text-align:center;background:#ffd814;border:1px solid #fcd200;color:#0f1111!important;text-decoration:none!important;font-weight:700;border-radius:999px;padding:10px 18px;margin-top:auto;font-size:.95em;box-shadow:0 2px 5px rgba(0,0,0,.08);cursor:pointer}.bap-lx-btn:hover{filter:brightness(.96)}.bap-lx-big{display:block;max-width:380px;margin:14px 0 0;padding:13px 18px;font-size:1.02em}.bap-lx-sm{padding:6px 12px;font-size:.85em}.bap-lx-green{background:#16a34a;border-color:#15803d;color:#fff!important}.bap-lx-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}.bap-lx table{width:100%;border-collapse:collapse;font-size:.93em;margin:0}.bap-lx th,.bap-lx td{border-bottom:1px solid #e3e6e6;padding:9px 8px;text-align:left;vertical-align:middle}.bap-lx thead th{background:#f0f2f2}.bap-lx-title{margin:6px 0 4px!important;font-size:1.25em!important;line-height:1.25!important}.bap-lx-pc{display:grid;gap:10px;grid-template-columns:1fr 1fr;margin:10px 0}.bap-lx-pro{color:#067d62;font-weight:700}.bap-lx-con{color:#b12704;font-weight:700}.bap-lx-specs{margin-top:8px!important}.bap-lx-specs caption{text-align:left;font-weight:700;padding:6px 0}.bap-lx-specs th{width:42%;background:#f7fafa;font-weight:600}.bap-lx-disc{font-size:.78em!important;color:#565959}.bap-lx-how{font-size:.95em;color:#333}.bap-lx-rev{border:0;border-top:4px solid #111;border-radius:0;background:#faf8f3;padding:22px}.bap-lx-kicker{font-size:.78em;font-weight:800;letter-spacing:.06em;text-transform:uppercase;color:#b45309;margin:0!important}.bap-lx-kicker2{font-weight:800;margin:14px 0 4px!important}.bap-lx-verdict{font-size:1.05em;font-style:italic}.bap-lx-also{border-top:1px solid #e7e2d6;margin-top:14px;padding-top:6px}.bap-lx-also a{color:#b45309;font-weight:700}.bap-lx-rank-top{background:#0f172a;color:#f8fafc;border:0}.bap-lx-rank-top .bap-lx-disc{color:#94a3b8}.bap-lx-ol{list-style:none;padding:0!important}.bap-lx-ol a{display:flex;align-items:center;gap:12px;color:#f8fafc!important;text-decoration:none!important;padding:8px 0;border-bottom:1px solid #1e293b}.bap-lx-n{width:28px;height:28px;border-radius:50%;background:#f59e0b;color:#0f172a;font-weight:800;display:grid;place-items:center;flex:none}.bap-lx-rn{flex:1}.bap-lx-score{font-weight:800;background:#22c55e;color:#04210f;border-radius:6px;padding:2px 8px}.bap-lx-rhead{display:flex;align-items:center;gap:12px}.bap-lx-big-n{font-size:2.4em;font-weight:900;color:#cbd5e1;line-height:1}.bap-lx-rhead>div{flex:1}.bap-lx-score-big{font-size:1.3em;padding:6px 10px}.bap-lx-bars{display:grid;gap:6px;margin:10px 0}.bap-lx-bar{display:grid;grid-template-columns:minmax(90px,30%) 1fr 34px;align-items:center;gap:8px;font-size:.9em}.bap-lx-bar i{height:8px;background:#e5e7eb;border-radius:9px;overflow:hidden}.bap-lx-bar b{display:block;height:100%;background:#22c55e}.bap-lx-bar em{font-style:normal;font-weight:700;text-align:right}.bap-lx-cmp th{background:#f8fafc;white-space:nowrap}.bap-lx-cmp thead th{vertical-align:bottom}.bap-lx-ok{color:#16a34a;font-weight:800;font-size:1.1em}.bap-lx-x{color:#dc2626;font-weight:800}.bap-lx-mini{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(230px,1fr))}.bap-lx-mini .bap-lx{margin:0}.bap-lx-dig{background:linear-gradient(135deg,#f0fdf4,#fff);border-color:#bbf7d0}.bap-lx-dhead{display:flex;gap:16px;align-items:flex-start}.bap-lx-dhead>div:first-child{flex:1}.bap-lx-dscore{text-align:center;background:#16a34a;color:#fff;border-radius:12px;padding:10px 14px;min-width:96px}.bap-lx-dscore b{font-size:2em;display:block;line-height:1}.bap-lx-dscore span{color:#fde68a;display:block}.bap-lx-dscore small{font-size:.7em;opacity:.9}.bap-lx-cols{display:grid;gap:16px;grid-template-columns:1fr 1fr}.bap-lx-guar{background:#fefce8;border:1px dashed #eab308;border-radius:8px;padding:10px 12px}.bap-lx-verdict-box{background:#f8fafc;border-radius:10px;padding:14px;margin-top:12px}.bap-lx-bridge{border:2px solid #16a34a;background:#fff}.bap-lx-problem{font-weight:700;color:#b91c1c}.bap-lx-checks{list-style:none;padding:0!important}.bap-lx-checks li{padding-left:28px;position:relative;margin:6px 0}.bap-lx-checks li::before{content:"✓";position:absolute;left:0;top:-1px;width:20px;height:20px;border-radius:50%;background:#16a34a;color:#fff;font-size:.8em;display:grid;place-items:center}.bap-lx-local{background:#0b3b5c;color:#fff;border:0}.bap-lx-local .bap-lx-mut{color:#cfe3f1}.bap-lx-row{display:flex;flex-wrap:wrap;gap:10px;margin-top:10px}.bap-lx-wa{background:#25d366;border-color:#1ebe5b;color:#fff!important}.bap-lx-tel{background:#fff;border-color:#fff}.bap-lx-steps{counter-reset:s;list-style:none;padding:0!important}.bap-lx-steps li{counter-increment:s;padding-left:38px;position:relative;margin:10px 0}.bap-lx-steps li::before{content:counter(s);position:absolute;left:0;top:-2px;width:28px;height:28px;border-radius:50%;background:#f59e0b;color:#111;font-weight:800;display:grid;place-items:center}.bap-lx-tags span{display:inline-block;background:#eef2f7;border-radius:99px;padding:4px 12px;margin:3px;font-size:.9em}.bap-lead-form{display:grid;gap:8px}.bap-lead-form input,.bap-lead-form textarea{width:100%;font:inherit;font-size:16px;padding:12px;border:1px solid #cbd5e1;border-radius:8px;color:#111;background:#fff}.bap-hp{position:absolute!important;left:-9999px!important}.bap-lead-ok{background:#dcfce7;color:#14532d;border-radius:8px;padding:10px}.bap-lx-orc .bap-lx-cols{align-items:start}.bap-lx-cta-meio{padding:16px 18px}.bap-sv-hero{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,1fr);gap:22px;align-items:center;background:linear-gradient(135deg,#0b3b5c 0%,#0f5e8c 60%,#1277b0 100%);color:#fff;border:0;border-radius:18px;padding:clamp(20px,3.5vw,34px);box-shadow:0 14px 34px rgba(11,59,92,.28)}.bap-sv-kicker{display:inline-block;background:rgba(255,255,255,.15);border-radius:99px;padding:4px 12px;font-weight:700;font-size:.85em;margin:0 0 8px!important}.bap-sv-title{font-size:clamp(21px,2.6vw,28px);font-weight:800;line-height:1.2;margin:0 0 10px!important}.bap-sv-check{list-style:none;padding:0!important;margin:6px 0 0!important;display:grid;gap:5px}.bap-sv-check li{padding-left:26px;position:relative}.bap-sv-check li::before{content:"✓";position:absolute;left:0;top:0;width:19px;height:19px;border-radius:50%;background:#22c55e;color:#fff;font-size:.75em;font-weight:900;display:grid;place-items:center}.bap-sv-act{display:flex;flex-direction:column;gap:10px}.bap-sv-act .bap-lx-btn{margin:0;width:100%}.bap-sv-big{font-size:1.08em!important;padding:15px 18px!important;box-shadow:0 8px 20px rgba(37,211,102,.35)!important}.bap-sv-link{color:#cfe8fb!important;text-align:center;font-size:.9em}.bap-sv-sec{border:0;padding:clamp(18px,3vw,28px);background:#fff}.bap-sv-alt{background:#f1f6fb;border-radius:18px}.bap-sv-h{font-size:clamp(20px,2.4vw,26px);font-weight:800;margin:0 0 14px!important;color:#0b3b5c}.bap-sv-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(210px,1fr))}.bap-sv-card{position:relative;background:#fff;border:1px solid #dbe7f1;border-radius:14px;padding:18px 16px 14px 56px;box-shadow:0 2px 8px rgba(15,94,140,.06);transition:transform .15s,box-shadow .15s}.bap-sv-card:hover{transform:translateY(-2px);box-shadow:0 10px 22px rgba(15,94,140,.14)}.bap-sv-ic{position:absolute;left:16px;top:18px;width:28px;height:28px;border-radius:9px;background:#e0f2fe;color:#0f5e8c;font-weight:900;display:grid;place-items:center}.bap-sv-ct{font-weight:800;margin:0 0 4px!important;color:#0b3b5c}.bap-sv-steps{list-style:none;padding:0!important;margin:0!important;display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(180px,1fr))}.bap-sv-steps li{background:#fff;border-radius:14px;padding:16px;display:flex;gap:12px;align-items:flex-start;box-shadow:0 2px 8px rgba(15,94,140,.06)}.bap-sv-steps li span{flex:none;width:34px;height:34px;border-radius:50%;background:#f59e0b;color:#111;font-weight:900;display:grid;place-items:center}.bap-sv-steps li p{margin:4px 0 0!important}.bap-sv-chips span{display:inline-block;background:#eef5fb;border:1px solid #dbe7f1;border-radius:99px;padding:5px 12px;margin:4px;font-size:.9em}.bap-sv-final{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0;padding:0;border:0;border-radius:18px;overflow:hidden;box-shadow:0 14px 34px rgba(11,59,92,.22)}.bap-sv-fl{background:linear-gradient(135deg,#0b3b5c,#0f5e8c);color:#fff;padding:clamp(20px,3vw,30px)}.bap-sv-fl .bap-lx-btn{margin-top:16px}.bap-sv-fr{background:#fff;padding:clamp(20px,3vw,30px)}.bap-sv-banner{display:flex;align-items:center;gap:16px;flex-wrap:wrap;background:#fff8e1;border:1px solid #fde68a;border-left:6px solid #f59e0b;border-radius:14px;padding:16px 18px}.bap-sv-bi{flex:none;width:46px;height:46px;border-radius:50%;background:#25d366;display:grid;place-items:center;font-size:1.3em}.bap-sv-bt{flex:1;min-width:180px}.bap-sv-bh{font-weight:800;font-size:1.08em;margin:0!important;color:#7c2d12}.bap-sv-bs{margin:2px 0 0!important;color:#78350f;font-size:.92em}.bap-sv-ba{display:flex;gap:8px;flex-wrap:wrap}.bap-sv-ba .bap-lx-btn{margin:0}.bap-sv-ghost{background:#fff;border-color:#f59e0b}@media(max-width:700px){.bap-sv-hero,.bap-sv-final{grid-template-columns:1fr}.bap-sv-ba{width:100%}.bap-sv-ba .bap-lx-btn{flex:1}}.bap-lx-cta-meio .bap-lx-h{margin:0 0 4px!important}.bap-landing{padding:0;border:0;border-radius:0;background:transparent;margin:0}.bap-landing h1{font-size:clamp(30px,5vw,48px)!important;line-height:1.08!important;margin:.2em 0 .3em!important;color:#fff!important}.bap-landing h2{font-size:clamp(24px,3.4vw,34px)!important;line-height:1.15!important;margin:0 0 18px!important}.bap-lp-hero{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:28px;align-items:center;background:linear-gradient(135deg,#0b3b5c,#0f5e8c);color:#fff;border-radius:18px;padding:clamp(22px,4vw,48px)}.bap-lp-kicker{display:inline-block;background:rgba(255,255,255,.14);border-radius:99px;padding:4px 12px;font-weight:700;font-size:.85em;margin:0}.bap-lp-sub{font-size:1.15em;color:#dbeafe}.bap-lp-big{font-size:1.08em;padding:14px 24px}.bap-lp-gar{list-style:none;padding:0!important;margin:16px 0 0!important;display:grid;gap:6px}.bap-lp-gar li{padding-left:26px;position:relative}.bap-lp-gar li::before{content:"✓";position:absolute;left:0;color:#4ade80;font-weight:900}.bap-lp-hero-form{background:#fff;color:#111;border-radius:14px;padding:20px;box-shadow:0 18px 40px rgba(0,0,0,.25)}.bap-lp-hero-form .bap-lx-mut{color:#475569}.bap-lp-sec{padding:clamp(26px,4vw,48px) 4px}.bap-lp-alt{background:#f1f5f9;border-radius:18px;padding:clamp(22px,4vw,44px)}.bap-lp-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}.bap-lp-card{background:#fff;border:1px solid #e2e8f0;border-radius:14px;padding:18px}.bap-lp-card h3{margin:0 0 6px!important;font-size:1.15em!important}.bap-lp-card a{font-weight:700;color:#0f5e8c}.bap-lp-steps li{font-size:1.05em}.bap-lp-faq details{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:12px 16px;margin:8px 0}.bap-lp-faq summary{font-weight:700;cursor:pointer}.bap-lp-final{text-align:center;background:#0b3b5c;color:#fff;border-radius:18px;padding:clamp(24px,4vw,48px);margin:10px 0 30px}.bap-lp-final h2{color:#fff!important}.bap-lp-final .bap-lx-row{justify-content:center}@media(max-width:760px){.bap-lp-hero{grid-template-columns:1fr}}.bap-barra{position:fixed;left:0;right:0;bottom:0;z-index:99998;display:none;gap:0;background:#0b3b5c;box-shadow:0 -4px 16px rgba(0,0,0,.2);padding-bottom:env(safe-area-inset-bottom)}.bap-barra a{flex:1;text-align:center;color:#fff!important;text-decoration:none!important;font:700 15px/1.2 system-ui,sans-serif;padding:14px 6px}.bap-barra a.bap-b-wa{background:#25d366}.bap-barra a.bap-b-orc{background:#f59e0b;color:#111!important}@media(max-width:820px){.bap-barra{display:flex}body.bap-tem-barra{padding-bottom:58px}}@media(max-width:700px){.bap-lx{margin:18px 0}.bap-lx-btn{border-radius:12px;white-space:normal}.bap-sv-hero,.bap-lp-hero{padding:20px 16px!important;border-radius:14px;gap:16px}.bap-sv-title{font-size:21px!important}.bap-sv-banner{padding:14px;gap:10px}.bap-sv-bi{display:none}.bap-sv-bt{min-width:0}.bap-sv-ba{flex-direction:column;width:100%}.bap-sv-ba .bap-lx-btn{width:100%}.bap-sv-sec{padding:16px 2px}.bap-sv-alt,.bap-lp-alt{padding:18px 14px;border-radius:14px}.bap-sv-card{padding:14px 14px 12px 50px}.bap-sv-ic{left:12px;top:14px}.bap-sv-fl,.bap-sv-fr{padding:20px 16px}.bap-lp-sec{padding:22px 0}.bap-lp-hero-form{padding:16px}.bap-lp-big,.bap-lp-hero .bap-lx-btn,.bap-lp-final .bap-lx-btn,.bap-sv-fl .bap-lx-btn{display:block;width:100%;max-width:none}.bap-lx-row{flex-direction:column}.bap-lp-final{padding:24px 16px}.bap-sv-chips span,.bap-lx-tags span{margin:3px;padding:4px 10px;font-size:.85em}.bap-toc{padding:12px 14px!important}}.bap-hm{font-family:inherit}.bap-hm h2{font-size:clamp(22px,3vw,30px)!important;font-weight:800!important;margin:0 0 16px!important}.bap-hm-hero{border-radius:18px;padding:clamp(24px,5vw,56px);margin:0 0 10px}.bap-hm-kicker{display:inline-block;border-radius:99px;padding:4px 12px;font-weight:700;font-size:.85em;margin:0 0 8px!important}.bap-hm h1{font-size:clamp(28px,4.6vw,46px)!important;line-height:1.1!important;font-weight:800!important;margin:.1em 0 .3em!important}.bap-hm-sub{font-size:1.12em;max-width:760px}.bap-hm-selos{list-style:none;padding:0!important;margin:14px 0 0!important;display:flex;flex-wrap:wrap;gap:8px 18px}.bap-hm-selos li::before{content:"✓ ";font-weight:900}.bap-hm-sec{padding:clamp(22px,4vw,40px) 0}.bap-hm-alt{background:#f6f7f9;border-radius:18px;padding:clamp(20px,4vw,36px)}.bap-hm-grid{display:grid;gap:18px;grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}.bap-hm-card{display:flex;flex-direction:column;background:#fff;border:1px solid #e5e7eb;border-radius:14px;overflow:hidden;text-decoration:none!important;color:inherit!important;transition:transform .15s,box-shadow .15s}.bap-hm-card:hover{transform:translateY(-3px);box-shadow:0 12px 26px rgba(0,0,0,.1)}.bap-hm-img{position:relative;aspect-ratio:16/9;background:#eef2f7;overflow:hidden}.bap-hm-img img{width:100%;height:100%;object-fit:cover;display:block}.bap-hm-noimg{width:100%;height:100%}.bap-hm-tag{position:absolute;left:10px;top:10px;background:rgba(17,24,39,.85);color:#fff;font-size:.72em;font-weight:700;border-radius:6px;padding:3px 8px;text-transform:uppercase;letter-spacing:.03em}.bap-hm-ct{padding:14px 16px 16px;display:flex;flex-direction:column;gap:6px;flex:1}.bap-hm-ct h3{font-size:1.08em!important;line-height:1.3!important;margin:0!important;font-weight:800!important}.bap-hm-ct p{margin:0!important;color:#4b5563;font-size:.93em;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}.bap-hm-go{margin-top:auto;font-weight:800;font-size:.92em}.bap-hm-dest{display:grid;gap:18px;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr)}.bap-hm-big h3{font-size:1.45em!important}.bap-hm-lado{display:grid;gap:18px}.bap-hm-mini .bap-hm-img{aspect-ratio:21/9}.bap-hm-chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}.bap-hm-chips a{border-radius:99px;padding:7px 14px;font-weight:700;font-size:.9em;text-decoration:none!important}.bap-hm-passos{list-style:none;padding:0!important;margin:0!important;display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}.bap-hm-passos li{display:flex;gap:12px;align-items:flex-start;background:#fff;border-radius:14px;padding:16px;border:1px solid #e5e7eb}.bap-hm-passos span{flex:none;width:34px;height:34px;border-radius:50%;display:grid;place-items:center;font-weight:900}.bap-hm-passos p{margin:4px 0 0!important}.bap-hm-aviso{font-size:.82em;color:#6b7280;text-align:center;margin:10px 0 30px!important}.bap-hm-portal .bap-hm-hero{background:linear-gradient(135deg,#0f3d2e,#14532d 55%,#166534);color:#fff}.bap-hm-portal .bap-hm-kicker{background:rgba(255,255,255,.15)}.bap-hm-portal .bap-hm-sub{color:#dcfce7}.bap-hm-portal .bap-hm-go{color:#15803d}.bap-hm-portal .bap-hm-selos li::before{color:#86efac}.bap-hm-portal .bap-hm-chips2 a{background:#ecfdf5;color:#065f46!important;border:1px solid #a7f3d0}.bap-hm-portal .bap-hm-passos span{background:#16a34a;color:#fff}.bap-hm-vitrine .bap-hm-hero{background:linear-gradient(135deg,#131921,#232f3e);color:#fff}.bap-hm-vitrine .bap-hm-kicker{background:#febd69;color:#131921}.bap-hm-vitrine .bap-hm-sub{color:#e5e7eb}.bap-hm-vitrine .bap-hm-chips a{background:#fff;color:#131921!important}.bap-hm-vitrine .bap-hm-selos li::before{color:#febd69}.bap-hm-vitrine .bap-hm-shop .bap-hm-go{display:block;text-align:center;background:#ffd814;border:1px solid #fcd200;border-radius:99px;padding:9px;color:#0f1111}.bap-hm-vitrine .bap-hm-tag{background:#c45500}.bap-hm-vitrine .bap-hm-passos span{background:#febd69;color:#131921}@media(max-width:760px){.bap-hm-dest{grid-template-columns:1fr}.bap-hm-hero{padding:24px 18px;border-radius:14px}.bap-hm h1{font-size:28px!important}.bap-hm-grid{grid-template-columns:1fr}}.bap-lx.bap-hm{border:0;padding:0;background:transparent;margin:0}@media(max-width:600px){.bap-lx{padding:14px;border-radius:10px}.bap-lx-pc,.bap-lx-cols{grid-template-columns:1fr}.bap-lx-big{max-width:none}.bap-lx-dhead{flex-direction:column}}
CSS
    . '</style>';
}, 50);

// 6b2) Pagina principal (landing): sem cara de blog (sem titulo do tema, data, barra lateral, comentarios) e largura total
add_filter('body_class', function ($c) {
    if (is_singular()) { $p = get_post(); if ($p && strpos((string) $p->post_content, 'bap-landing') !== false) $c[] = 'bap-landing-page'; }
    if (is_single() && function_exists('bap_lead_cfg')) { $l = bap_lead_cfg(); if (!empty($l['modo_servico'])) $c[] = 'bap-modo-servico'; }
    return $c;
});
// 6b3) Site de aluguel: artigos com cara de pagina de servico (titulo fica; somem barra lateral, data, autor, comentarios, relacionados do tema)
add_action('wp_head', function () {
    if (!is_single() || !function_exists('bap_lead_cfg')) return;
    $l = bap_lead_cfg();
    if (empty($l['modo_servico'])) return;
    echo '<style id="bap-modo-servico">body.bap-modo-servico .entry-meta,body.bap-modo-servico .post-meta,body.bap-modo-servico #secondary,body.bap-modo-servico .sidebar,body.bap-modo-servico aside.widget-area,'
       . 'body.bap-modo-servico .comments-area,body.bap-modo-servico #comments,body.bap-modo-servico .post-navigation,body.bap-modo-servico .related-posts,body.bap-modo-servico .author-box{display:none!important}'
       . 'body.bap-modo-servico #primary,body.bap-modo-servico .content-area,body.bap-modo-servico .site-main,body.bap-modo-servico article{width:100%!important;max-width:920px!important;float:none!important;margin-left:auto!important;margin-right:auto!important}'
       . '</style>';
}, 60);
add_action('wp_head', function () {
    if (!is_singular()) return;
    $p = get_post();
    if (!$p || strpos((string) $p->post_content, 'bap-landing') === false) return;
    echo '<style id="bap-landing-page">body.bap-landing-page .entry-header,body.bap-landing-page .page-header,body.bap-landing-page .entry-title,body.bap-landing-page .entry-meta,body.bap-landing-page .post-meta,'
       . 'body.bap-landing-page .breadcrumbs,body.bap-landing-page .breadcrumb,body.bap-landing-page #secondary,body.bap-landing-page .sidebar,body.bap-landing-page aside.widget-area,body.bap-landing-page .comments-area,'
       . 'body.bap-landing-page #comments,body.bap-landing-page .post-navigation,body.bap-landing-page .related-posts,body.bap-landing-page .bap-related,body.bap-landing-page .author-box,body.bap-landing-page .wp-block-post-title,body.bap-landing-page .wp-block-post-featured-image,body.bap-landing-page .wp-block-post-date,body.bap-landing-page .wp-block-post-terms,body.bap-landing-page .wp-block-comments{display:none!important}'
       . 'body.bap-landing-page #primary,body.bap-landing-page .content-area,body.bap-landing-page main,body.bap-landing-page .site-main,body.bap-landing-page article,body.bap-landing-page .entry-content{width:100%!important;max-width:1180px!important;float:none!important;margin-left:auto!important;margin-right:auto!important}'
       . '</style>';
}, 60);

// 6b4) Celular: menos margem lateral, titulo proporcional e sem rolagem para o lado (site de aluguel e pagina principal)
add_action('wp_head', function () {
    $alvo = 'body.bap-landing-page,body.bap-modo-servico';
    echo '<style id="bap-mobile">'
       . $alvo . '{overflow-x:clip}'
       . '@media(max-width:700px){'
       . 'body.bap-landing-page,body.bap-modo-servico{--wp--style--root--padding-left:14px!important;--wp--style--root--padding-right:14px!important}'
       . 'body.bap-modo-servico .wp-block-post-title,body.bap-modo-servico h1.entry-title{font-size:27px!important;line-height:1.18!important;font-weight:800!important;letter-spacing:-.01em}'
       . 'body.bap-modo-servico .entry-content h2,body.bap-modo-servico .wp-block-post-content h2{font-size:23px!important;line-height:1.22!important;font-weight:800!important}'
       . 'body.bap-modo-servico .entry-content h3,body.bap-modo-servico .wp-block-post-content h3{font-size:19px!important;font-weight:700!important}'
       . 'body.bap-modo-servico .entry-content,body.bap-modo-servico .wp-block-post-content{font-size:17px;line-height:1.6}'
       . 'body.bap-modo-servico .wp-block-post-featured-image{margin-left:-14px!important;margin-right:-14px!important}'
       . 'body.bap-modo-servico .wp-block-post-featured-image img{border-radius:0}'
       . 'body.bap-landing-page .entry-content,body.bap-landing-page .wp-block-post-content{margin-left:0!important;margin-right:0!important;padding-left:0!important;padding-right:0!important;width:auto!important}'
       . 'body.bap-landing-page .bap-landing{padding:0!important}'
       . 'body.bap-landing-page .bap-landing h2{font-size:24px!important;font-weight:800!important}'
       . 'body.bap-landing-page .bap-landing h1{font-size:29px!important}'
       . 'body.bap-landing-page main,body.bap-landing-page .wp-site-blocks>main{margin-top:0!important;padding-top:8px!important}'
       . '.wp-block-table,.entry-content table{display:block;overflow-x:auto;-webkit-overflow-scrolling:touch}'
       . '}'
       . 'body.bap-landing-page .bap-landing h1,body.bap-landing-page .bap-landing h2,.bap-sv-title{font-weight:800!important;letter-spacing:-.01em}'
       . 'body.bap-landing-page main.wp-block-group{margin-top:0!important}body.bap-landing-page main>.wp-block-group{padding-top:16px!important}'
       . '</style>';
}, 61);

// 6c2) Site de aluguel: faixa de contato logo no inicio de todo artigo e barra fixa tambem no computador
add_filter('the_content', function ($c) {
    if (!is_single() || !in_the_loop() || !is_main_query() || !function_exists('bap_lead_cfg')) return $c;
    $l = bap_lead_cfg();
    if (empty($l['modo_servico']) || empty($l['ativo']) || empty($l['whatsapp']) || bap_barra_topo_ativa()) return $c;
    $serv = trim((string) (isset($l['servico']) ? $l['servico'] : ''));
    $cid = trim((string) (isset($l['cidade']) ? $l['cidade'] : ''));
    $tit = $serv ? ucfirst($serv) . ($cid ? ' em ' . $cid : '') : 'Atendimento rápido';
    $topo = '<div class="bap-topo"><div class="bap-topo-t"><p class="bap-topo-h">' . esc_html($tit) . '</p>'
          . '<p class="bap-topo-s">✓ Orçamento sem compromisso · ✓ Resposta rápida pelo WhatsApp</p></div>'
          . '<div class="bap-topo-b"><a class="bap-topo-wa" href="#bap-wa">💬 Chamar no WhatsApp</a><a class="bap-topo-tel" href="#bap-tel">📞 Ligar</a></div></div>';
    return $topo . $c;
}, 5);
add_action('wp_head', function () {
    if (!function_exists('bap_lead_cfg')) return;
    $l = bap_lead_cfg();
    if (empty($l['modo_servico']) || empty($l['ativo'])) return;
    echo '<style id="bap-topo">'
       . '.bap-topo{display:flex;align-items:center;gap:16px;flex-wrap:wrap;background:linear-gradient(135deg,#0b3b5c,#0f5e8c);color:#fff;border-radius:14px;padding:16px 18px;margin:0 0 22px;box-shadow:0 10px 24px rgba(11,59,92,.25)}'
       . '.bap-topo-t{flex:1 1 100%}.bap-topo p{margin:0!important}.bap-topo-h{font-weight:800;font-size:1.15em;line-height:1.25}.bap-topo-s{color:#cfe8fb;font-size:.9em;margin-top:4px!important}'
       . '.bap-topo-b{display:flex;gap:8px;flex-wrap:wrap}.bap-topo-b a{display:inline-block;text-decoration:none!important;font-weight:800;border-radius:10px;padding:12px 18px;font-size:.98em;text-align:center}'
       . '.bap-topo-wa{background:#25d366;color:#fff!important;box-shadow:0 6px 16px rgba(37,211,102,.35)}.bap-topo-tel{background:#fff;color:#0b3b5c!important}'
       . '@media(max-width:700px){.bap-topo{padding:14px;gap:10px;border-radius:12px}.bap-topo-b{width:100%}.bap-topo-b a{flex:1;padding:12px 6px;white-space:nowrap;font-size:.92em}'
       . 'body.bap-modo-servico .wp-block-post-featured-image img{max-height:190px;object-fit:cover}}'
       . '.bap-barra-d{position:fixed;left:0;right:0;margin:0 auto;width:max-content;bottom:18px;transform:translateY(150%);z-index:99997;display:flex;align-items:center;gap:14px;background:#0b3b5c;color:#fff;border-radius:16px;padding:10px 12px 10px 20px;box-shadow:0 14px 34px rgba(0,0,0,.28);transition:transform .35s;max-width:calc(100% - 40px);font:15px/1.3 system-ui,sans-serif}'
       . '.bap-barra-d.on{transform:translateY(0)}.bap-barra-d span{white-space:nowrap}.bap-barra-d b{font-weight:800}.bap-barra-d a{text-decoration:none!important;font-weight:800;border-radius:10px;padding:11px 16px;white-space:nowrap}'
       . '.bap-barra-d .w{background:#25d366;color:#fff!important}.bap-barra-d .t{background:#fff;color:#0b3b5c!important}.bap-barra-d .o{background:#f59e0b;color:#111!important}'
       . '.bap-barra-d .x{background:none;border:0;color:#cfe8fb;font-size:20px;cursor:pointer;padding:0 4px}@media(max-width:820px){.bap-barra-d{display:none}}'
       . '</style>';
}, 62);
add_action('wp_footer', function () {
    if (is_admin() || !function_exists('bap_lead_cfg')) return;
    $l = bap_lead_cfg();
    if (empty($l['modo_servico']) || empty($l['ativo']) || empty($l['whatsapp']) || empty($l['barra']) || bap_barra_topo_ativa()) return;
    $serv = trim((string) (isset($l['servico']) ? $l['servico'] : ''));
    $cid = trim((string) (isset($l['cidade']) ? $l['cidade'] : ''));
    $txt = $serv ? 'Precisa de ' . $serv . ($cid ? ' em ' . $cid : '') . '?' : 'Precisa de ajuda agora?';
    echo '<div class="bap-barra-d" id="bap-barra-d"><span><b>' . esc_html($txt) . '</b> Resposta rápida, sem compromisso.</span>'
       . '<a class="w" href="#bap-wa">💬 WhatsApp</a><a class="t" href="#bap-tel">📞 Ligar</a><a class="o" href="' . esc_url(home_url('/#orcamento')) . '">Orçamento grátis</a>'
       . '<button class="x" type="button" aria-label="Fechar">×</button></div>'
       . '<script>(function(){var b=document.getElementById("bap-barra-d");if(!b)return;if(document.getElementById("orcamento"))b.querySelector(".o").href="#orcamento";'
       . 'var f=false;b.querySelector(".x").onclick=function(){f=true;b.classList.remove("on")};'
       . 'function v(){if(!f)b.classList.toggle("on",window.scrollY>350)}window.addEventListener("scroll",v,{passive:true});v();})();</script>';
}, 20);

// 6c) Aluguel de sites: o contato de quem alugou (WhatsApp, telefone, e-mail) entra em todos os botoes e formularios
if (!function_exists('bap_lead_cfg')) {
function bap_lead_cfg() { $c = get_option('bap_lead'); return is_array($c) ? $c : array(); }
}
if (!function_exists('bap_lead_contar')) {
function bap_lead_contar($tipo, $pagina) {
    $s = get_option('bap_lead_stats', array());
    if (!is_array($s)) $s = array();
    $m = gmdate('Y-m');
    if (!isset($s[$m]) || !is_array($s[$m])) $s[$m] = array();
    $s[$m][$tipo] = (isset($s[$m][$tipo]) ? (int) $s[$m][$tipo] : 0) + 1;
    $pg = substr((string) $pagina, 0, 200);
    if ($pg) {
        if (!isset($s[$m]['paginas']) || !is_array($s[$m]['paginas'])) $s[$m]['paginas'] = array();
        $s[$m]['paginas'][$pg] = (isset($s[$m]['paginas'][$pg]) ? (int) $s[$m]['paginas'][$pg] : 0) + 1;
        arsort($s[$m]['paginas']);
        $s[$m]['paginas'] = array_slice($s[$m]['paginas'], 0, 30, true);
    }
    update_option('bap_lead_stats', array_slice($s, -24, null, true), false);
}
}
if (!function_exists('bap_lead_receber')) {
function bap_lead_receber($r) {
    $p = $r->get_json_params();
    if (!is_array($p)) $p = $r->get_params();
    if (!empty($p['site'])) return array('ok' => true); // robo (campo escondido preenchido)
    $ip = isset($_SERVER['REMOTE_ADDR']) ? (string) $_SERVER['REMOTE_ADDR'] : '';
    $k = 'bap_lead_' . md5($ip);
    $n = (int) get_transient($k);
    if ($n >= 5) return new WP_Error('limite', 'Muitos envios', array('status' => 429));
    set_transient($k, $n + 1, HOUR_IN_SECONDS);
    $nome = sanitize_text_field(isset($p['nome']) ? $p['nome'] : '');
    $tel = sanitize_text_field(isset($p['telefone']) ? $p['telefone'] : '');
    $msg = sanitize_textarea_field(isset($p['mensagem']) ? $p['mensagem'] : '');
    $pag = esc_url_raw(isset($p['pagina']) ? $p['pagina'] : '');
    if ($nome === '' || $tel === '') return new WP_Error('dados', 'Preencha nome e telefone', array('status' => 400));
    $c = bap_lead_cfg();
    $para = !empty($c['email']) ? $c['email'] : get_option('admin_email');
    $assunto = 'Novo pedido de orçamento pelo site: ' . $nome;
    $corpo = "Nome: $nome\nTelefone/WhatsApp: $tel\nMensagem: $msg\nPágina: $pag\n\nEnviado pelo site " . home_url('/');
    @wp_mail($para, $assunto, $corpo);
    bap_lead_contar('form', $pag);
    do_action('bap_lead_recebido', array('nome' => $nome, 'telefone' => $tel, 'mensagem' => $msg, 'pagina' => $pag, 'origem' => isset($p['origem']) ? $p['origem'] : array(), 'cid' => isset($p['cid']) ? $p['cid'] : ''));
    $u = get_option('bap_lead_ultimos', array());
    if (!is_array($u)) $u = array();
    array_unshift($u, array('quando' => current_time('mysql'), 'nome' => mb_substr($nome, 0, 40), 'pagina' => $pag));
    update_option('bap_lead_ultimos', array_slice($u, 0, 30), false);
    return array('ok' => true);
}
}
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/lead-config', array(
        'methods' => 'POST', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($r) {
            $p = $r->get_json_params();
            $c = bap_lead_cfg();
            foreach (array('empresa', 'whatsapp', 'telefone', 'email', 'mensagem', 'servico', 'cidade') as $k) {
                if (isset($p[$k])) $c[$k] = $k === 'email' ? sanitize_email($p[$k]) : sanitize_text_field($p[$k]);
            }
            foreach (array('ativo', 'flutuante', 'barra', 'modo_servico', 'barra_topo') as $k) {
                if (isset($p[$k])) $c[$k] = (bool) $p[$k];
            }
            update_option('bap_lead', $c, false);
            if (function_exists('bap_limpar_cache')) bap_limpar_cache();
            return array('ok' => true, 'cfg' => $c);
        },
    ));
    register_rest_route('autopilot/v1', '/lead-stats', array(
        'methods' => 'GET', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function () {
            return array('stats' => get_option('bap_lead_stats', array()), 'cfg' => bap_lead_cfg(), 'ultimos' => get_option('bap_lead_ultimos', array()));
        },
    ));
    register_rest_route('autopilot/v1', '/lead', array('methods' => 'POST', 'permission_callback' => '__return_true', 'callback' => 'bap_lead_receber'));
    register_rest_route('autopilot/v1', '/lead-click', array(
        'methods' => 'POST', 'permission_callback' => '__return_true',
        'callback' => function ($r) {
            $t = sanitize_key((string) $r->get_param('tipo'));
            if (in_array($t, array('whatsapp', 'telefone'), true)) bap_lead_contar($t, esc_url_raw((string) $r->get_param('pagina')));
            if (function_exists('bap_crm_clique_reg')) bap_crm_clique_reg($r);
            return array('ok' => true);
        },
    ));
});
// 6d) Contador de visitas proprio (sem cookie, sem dado pessoal): mostra ao inquilino quanto o site recebe
if (!function_exists('bap_visita_registrar')) {
function bap_visita_registrar($r) {
    $ua = isset($_SERVER['HTTP_USER_AGENT']) ? strtolower((string) $_SERVER['HTTP_USER_AGENT']) : '';
    if ($ua === '' || preg_match('/bot|crawl|spider|slurp|preview|headless|lighthouse|pingdom|uptime|monitor|curl|wget|python|facebookexternalhit/', $ua)) return array('ok' => true);
    $path = substr((string) parse_url(esc_url_raw((string) $r->get_param('p')), PHP_URL_PATH), 0, 160);
    $ref = (string) $r->get_param('r');
    $fonte = preg_match('~google\.~', $ref) ? 'google' : (preg_match('~bing\.|duckduckgo|yahoo~', $ref) ? 'outras_buscas' : (preg_match('~facebook|instagram|whatsapp|t\.co|linkedin~', $ref) ? 'redes' : ($ref ? 'outros_sites' : 'direto')));
    $v = get_option('bap_visitas', array());
    if (!is_array($v)) $v = array();
    $d = gmdate('Y-m-d'); $m = gmdate('Y-m');
    if (!isset($v['dias'])) $v['dias'] = array();
    $v['dias'][$d] = (isset($v['dias'][$d]) ? (int) $v['dias'][$d] : 0) + 1;
    $v['dias'] = array_slice($v['dias'], -120, null, true);
    if (!isset($v['fontes'][$m])) $v['fontes'][$m] = array();
    $v['fontes'][$m][$fonte] = (isset($v['fontes'][$m][$fonte]) ? (int) $v['fontes'][$m][$fonte] : 0) + 1;
    $v['fontes'] = array_slice($v['fontes'], -13, null, true);
    if ($path) {
        if (!isset($v['paginas'][$m])) $v['paginas'][$m] = array();
        $v['paginas'][$m][$path] = (isset($v['paginas'][$m][$path]) ? (int) $v['paginas'][$m][$path] : 0) + 1;
        if (count($v['paginas'][$m]) > 300) { arsort($v['paginas'][$m]); $v['paginas'][$m] = array_slice($v['paginas'][$m], 0, 200, true); }
        $v['paginas'] = array_slice($v['paginas'], -13, null, true);
    }
    update_option('bap_visitas', $v, false);
    return array('ok' => true);
}
}
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/visita', array('methods' => 'POST', 'permission_callback' => '__return_true', 'callback' => 'bap_visita_registrar'));
    register_rest_route('autopilot/v1', '/visitas', array('methods' => 'GET', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function () { return get_option('bap_visitas', array()); }));
});
add_action('wp_footer', function () {
    if (is_admin() || is_user_logged_in() || is_preview()) return;
    echo '<script id="bap-visita">(function(){try{if(navigator.webdriver)return;var u=' . wp_json_encode(esc_url_raw(rest_url('autopilot/v1/visita'))) . ';'
       . 'var d=JSON.stringify({p:location.pathname,r:document.referrer||""});'
       . 'if(!(navigator.sendBeacon&&navigator.sendBeacon(u,new Blob([d],{type:"application/json"}))))fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:d,keepalive:true})}catch(e){}})();</script>';
}, 40);

add_action('wp_footer', function () {
    if (is_admin()) return;
    $c = bap_lead_cfg();
    $wa = preg_replace('/\D+/', '', isset($c['whatsapp']) ? $c['whatsapp'] : '');
    $tel = preg_replace('/[^\d+]+/', '', isset($c['telefone']) ? $c['telefone'] : '');
    $cfg = array('ativo' => !empty($c['ativo']), 'wa' => $wa, 'tel' => $tel ? $tel : $wa,
                 'msg' => isset($c['mensagem']) && $c['mensagem'] !== '' ? $c['mensagem'] : 'Olá! Vi o site e gostaria de um orçamento.',
                 'flutuante' => !empty($c['flutuante']) && !bap_barra_topo_ativa(), 'barra' => !empty($c['barra']) && !bap_barra_topo_ativa(), 'home' => esc_url_raw(home_url('/')),
                 'api' => esc_url_raw(rest_url('autopilot/v1/')));
    echo '<script id="bap-lead">(function(){var C=' . wp_json_encode($cfg) . ';'
       . 'var els=document.querySelectorAll(\'[data-bap-lead],a[href="#bap-wa"],a[href="#bap-tel"]\');'
       . 'if(!C.ativo||!C.wa){els.forEach(function(e){if(e.tagName!=="FORM")e.style.display="none"});}'
       . 'function org(){try{var k="bap_org",o=JSON.parse(localStorage.getItem(k)||"null");if(!o){var u=new URLSearchParams(location.search),r=document.referrer||"";var f=u.get("gclid")?"google_ads":(u.get("utm_source")||(/google\\./.test(r)?"google":/bing\\.|duckduckgo|yahoo/.test(r)?"outras_buscas":/facebook|instagram|whatsapp/.test(r)?"redes":r?"outros_sites":"direto"));o={f:f,p:location.pathname,m:u.get("utm_medium")||(f==="google"||f==="outras_buscas"?"organico":""),c:u.get("utm_campaign")||""};localStorage.setItem(k,JSON.stringify(o))}return o}catch(e){return{}}}'
       . 'window.bapOrg=org;function cid(){var m=document.cookie.match(/(?:^|; )_ga=GA\\d\\.\\d\\.([^;]+)/);return m?m[1]:""}function hit(t,l){var o=org();try{if(window.gtag)gtag("event",t==="whatsapp"?"clique_whatsapp":"clique_telefone",{page_location:location.href,local:l||"outro",origem:o.f||""})}catch(e){}try{navigator.sendBeacon(C.api+"lead-click",new Blob([JSON.stringify({tipo:t,pagina:location.href,local:l||"outro",origem:o,cid:cid()})],{type:"application/json"}))}catch(e){}}'
       . 'document.querySelectorAll(\'a[href="#bap-wa"]\').forEach(function(a){a.href="https://wa.me/"+C.wa+"?text="+encodeURIComponent(C.msg);a.target="_blank";a.rel="noopener";a.addEventListener("click",function(){hit("whatsapp",a.getAttribute("data-local"))})});'
       . 'document.querySelectorAll(\'a[href="#bap-tel"]\').forEach(function(a){a.href="tel:"+C.tel;a.addEventListener("click",function(){hit("telefone",a.getAttribute("data-local"))})});'
       . 'document.querySelectorAll(".bap-lead-form").forEach(function(f){f.addEventListener("submit",function(e){e.preventDefault();var d={};new FormData(f).forEach(function(v,k){d[k]=v});d.pagina=location.href;d.origem=org();d.cid=cid();'
       . 'var b=f.querySelector("button");if(b)b.disabled=true;fetch(C.api+"lead",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)}).then(function(r){return r.json()}).then(function(){try{if(window.gtag)gtag("event","generate_lead",{form_id:"orcamento",page_location:location.href})}catch(e){}var ok=f.querySelector(".bap-lead-ok");if(ok)ok.hidden=false;f.querySelectorAll("input,textarea").forEach(function(i){i.value=""})}).catch(function(){if(b)b.disabled=false})})});'
       . 'if(C.ativo&&C.wa&&C.barra){var st=document.createElement("style");st.textContent=".bap-barra{position:fixed;left:0;right:0;bottom:0;z-index:99998;display:none;background:#0b3b5c;box-shadow:0 -4px 16px rgba(0,0,0,.2);padding-bottom:env(safe-area-inset-bottom)}.bap-barra a{flex:1;text-align:center;color:#fff!important;text-decoration:none!important;font:700 15px/1.2 system-ui,sans-serif;padding:14px 6px}.bap-barra .bap-b-wa{background:#25d366}.bap-barra .bap-b-orc{background:#f59e0b;color:#111!important}@media(max-width:820px){.bap-barra{display:flex}body.bap-tem-barra{padding-bottom:58px}}";document.head.appendChild(st);'
       . 'var bb=document.createElement("div");bb.className="bap-barra";var orc=document.getElementById("orcamento")?"#orcamento":C.home+"#orcamento";'
       . 'bb.innerHTML=\'<a class="bap-b-wa" target="_blank" rel="noopener" href="https://wa.me/\'+C.wa+\'?text=\'+encodeURIComponent(C.msg)+\'">WhatsApp</a><a class="bap-b-tel" href="tel:\'+C.tel+\'">Ligar</a><a class="bap-b-orc" href="\'+orc+\'">Orçamento</a>\';'
       . 'bb.querySelector(".bap-b-wa").addEventListener("click",function(){hit("whatsapp")});bb.querySelector(".bap-b-tel").addEventListener("click",function(){hit("telefone")});'
       . 'document.body.appendChild(bb);document.body.classList.add("bap-tem-barra");C.flutuante=false;}'
       . 'if(C.ativo&&C.wa&&C.flutuante){var w=document.createElement("a");w.href="https://wa.me/"+C.wa+"?text="+encodeURIComponent(C.msg);w.target="_blank";w.rel="noopener";w.setAttribute("aria-label","WhatsApp");'
       . 'w.style.cssText="position:fixed;right:18px;bottom:calc(18px + env(safe-area-inset-bottom));width:58px;height:58px;border-radius:50%;background:#25d366;box-shadow:0 6px 18px rgba(0,0,0,.25);z-index:99999;display:flex;align-items:center;justify-content:center";'
       . 'w.innerHTML=\'<svg width="30" height="30" viewBox="0 0 24 24" fill="#fff"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2zm5.3 14.1c-.2.6-1.3 1.2-1.8 1.2-.5.1-1 .2-3.3-.7-2.8-1.1-4.6-4-4.7-4.2-.1-.2-1.1-1.5-1.1-2.9s.7-2 1-2.3c.3-.3.6-.3.8-.3h.6c.2 0 .4 0 .6.5l.9 2.1c.1.2.1.4 0 .5l-.4.6-.4.4c-.1.2-.3.3-.1.6.2.3.8 1.3 1.7 2.1 1.2 1 2.1 1.3 2.4 1.5.3.1.5.1.6-.1l.9-1.1c.2-.3.4-.2.7-.1l2 1c.3.1.5.2.6.3.1.2.1.7-.1 1.3z"/></svg>\';'
       . 'w.addEventListener("click",function(){hit("whatsapp")});document.body.appendChild(w);}'
       . 'if(!/Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent)){function fm(n){var d=n.replace(/\\D/g,"");if(d.indexOf("55")===0&&d.length>11)d=d.slice(2);return d.length===11?"("+d.slice(0,2)+") "+d.slice(2,7)+"-"+d.slice(7):d.length===10?"("+d.slice(0,2)+") "+d.slice(2,6)+"-"+d.slice(6):n}'
       . 'document.querySelectorAll(\'a[href^="tel:"]\').forEach(function(a){var n=a.getAttribute("href").slice(4),o=a.innerHTML;a.title="Número: "+fm(n);a.addEventListener("click",function(e){e.preventDefault();try{navigator.clipboard.writeText(fm(n))}catch(x){}a.innerHTML="📞 "+fm(n)+" (copiado)";setTimeout(function(){a.innerHTML=o},5000)})})}'
       . '})();</script>';
}, 30);

// 7) Atualizacao automatica deste plugin pelo sistema (sem baixar/subir arquivo)
//    So administradores (senha de aplicativo). Confere a sintaxe antes de gravar e guarda copia de seguranca.
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/self-update', array(
        'methods' => 'POST',
        'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($req) {
            $code = (string) $req->get_param('code');
            $sha  = (string) $req->get_param('sha256');
            if (!$code || hash('sha256', $code) !== $sha) return new WP_Error('bap_hash', 'Conteudo corrompido', array('status' => 400));
            if (strpos($code, 'Plugin Name: Blog Autopilot Helper') === false) return new WP_Error('bap_hdr', 'Arquivo errado', array('status' => 400));
            try { token_get_all($code, TOKEN_PARSE); } catch (\Throwable $e) {
                return new WP_Error('bap_syntax', 'Erro de sintaxe: ' . $e->getMessage(), array('status' => 400));
            }
            $file = __FILE__;
            if (!is_writable($file)) return new WP_Error('bap_perm', 'Sem permissao para gravar o plugin', array('status' => 500));
            @copy($file, $file . '.bak');
            $tmp = $file . '.tmp';
            if (file_put_contents($tmp, $code) === false || !rename($tmp, $file)) return new WP_Error('bap_write', 'Falha ao gravar', array('status' => 500));
            if (function_exists('opcache_invalidate')) @opcache_invalidate($file, true);
            return array('ok' => true, 'anterior' => BAP_VERSION);
        },
    ));
    register_rest_route('autopilot/v1', '/rollback', array(
        'methods' => 'POST',
        'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function () {
            $file = __FILE__;
            if (!file_exists($file . '.bak')) return new WP_Error('bap_nobak', 'Sem copia', array('status' => 404));
            copy($file . '.bak', $file);
            if (function_exists('opcache_invalidate')) @opcache_invalidate($file, true);
            return array('ok' => true);
        },
    ));
});


// 8) Redirecionamentos 301 (posts duplicados juntados num so): /endereco-antigo -> endereco certo
add_action('template_redirect', function () {
    $map = get_option('bap_redirects', array());
    if (!$map) return;
    $path = '/' . trim((string) parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH), '/');
    if (isset($map[$path]) && $map[$path]) { wp_redirect($map[$path], 301); exit; }
}, 1);
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/redirects', array(
        'methods' => 'POST',
        'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($req) {
            $map = get_option('bap_redirects', array());
            foreach ((array) $req->get_param('add') as $from => $to) {
                $from = '/' . trim((string) parse_url($from, PHP_URL_PATH), '/');
                if ($from !== '/' && wp_http_validate_url($to)) $map[$from] = esc_url_raw($to);
            }
            update_option('bap_redirects', $map, false);
            return array('total' => count($map));
        },
    ));
});


// 9) Limpa o cache do site (WP Rocket e outros) para as mudancas aparecerem na hora
if (!function_exists('bap_limpar_cache')) {
function bap_limpar_cache() {
    if (function_exists('rocket_clean_domain')) rocket_clean_domain();
    if (function_exists('rocket_clean_minify')) rocket_clean_minify();
    if (function_exists('wp_cache_clear_cache')) wp_cache_clear_cache();
    if (function_exists('w3tc_flush_all')) w3tc_flush_all();
    if (class_exists('LiteSpeed\Purge')) do_action('litespeed_purge_all');
    if (!headers_sent()) header('X-LiteSpeed-Purge: *', false); // Hostinger CDN obedece esse sinal
    wp_cache_flush();
}
}
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/purge', array(
        'methods' => 'POST',
        'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function () { bap_limpar_cache(); return array('ok' => true); },
    ));
});
add_action('update_option_bap_cta_estilo', 'bap_limpar_cache');


// 9b) Cache curto para paginas: o navegador sempre pergunta de novo e o CDN guarda so 10 minutos
//     (antes a hospedagem guardava a pagina por 7 dias e visitantes viam a versao antiga). O CDN nao guarda HTML.
add_action('template_redirect', function () {
    if (is_admin() || is_user_logged_in() || is_preview() || (defined('REST_REQUEST') && REST_REQUEST)) return;
    $ttl = (int) apply_filters('bap_cdn_ttl', 600);
    do_action('litespeed_control_set_ttl', $ttl);
    header_register_callback(function () use ($ttl) {
        if (headers_sent()) return;
        $tem = false;
        foreach (headers_list() as $h) { if (stripos($h, 'cache-control:') === 0 && preg_match('/no-store|no-cache|private/i', $h)) $tem = true; }
        if ($tem) return; // paginas que ja pedem "nao guardar" ficam como estao
        header_remove('Cache-Control');
        header('Cache-Control: no-cache, max-age=0'); // CDN nao guarda a pagina (o cache do servidor LiteSpeed continua acelerando)
    });
}, 0);
// toda alteracao de post/pagina feita pelo sistema limpa o cache do site e do CDN
add_action('rest_after_insert_post', function () { if (function_exists('bap_limpar_cache')) bap_limpar_cache(); }, 99);
add_action('rest_after_insert_page', function () { if (function_exists('bap_limpar_cache')) bap_limpar_cache(); }, 99);

// 9c) Google Analytics 4: o sistema grava o ID (G-...) e os cliques em WhatsApp, telefone e formulario viram eventos
add_action('wp_head', function () {
    if (is_admin() || is_user_logged_in() || is_preview()) return;
    $id = (string) get_option('bap_ga4', '');
    if (!preg_match('/^G-[A-Z0-9]{4,16}$/', $id)) return;
    // o script do Google (≈200 KB) so carrega depois que a pagina abriu ou no primeiro toque: nao atrasa o site
    echo '<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments)}gtag("js",new Date());gtag("config",' . wp_json_encode($id) . ');'
       . '(function(){var f=0;function c(){if(f)return;f=1;var s=document.createElement("script");s.async=1;s.src="https://www.googletagmanager.com/gtag/js?id=' . esc_js($id) . '";document.head.appendChild(s)}'
       . '["scroll","pointerdown","keydown","touchstart"].forEach(function(e){addEventListener(e,c,{once:true,passive:true})});'
       . 'addEventListener("load",function(){setTimeout(c,2500)})})();</script>';
}, 1);
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/ga4', array(
        'methods' => 'POST', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($r) {
            $id = strtoupper(trim((string) $r->get_param('id')));
            if ($id !== '' && !preg_match('/^G-[A-Z0-9]{4,16}$/', $id)) return new WP_Error('id', 'ID invalido (use G-XXXXXXX)', array('status' => 400));
            update_option('bap_ga4', $id, false);
            if (function_exists('bap_limpar_cache')) bap_limpar_cache();
            return array('ok' => true, 'ga4' => $id);
        },
    ));
});

// 9d) Velocidade: imagens do texto com largura e altura (sem pulo de layout), a primeira sem espera,
//     e a fonte do tema de blocos pre-carregada
add_filter('the_content', function ($c) {
    if (is_admin() || !is_singular() || strpos($c, '<img') === false) return $c;
    $n = 0;
    return preg_replace_callback('/<img\b[^>]*>/i', function ($m) use (&$n) {
        $tag = $m[0];
        $n++;
        if (!preg_match('/\sheight=/i', $tag) && preg_match('/\ssrc=["\']([^"\']+)["\']/i', $tag, $u) && strpos($u[1], '/wp-content/uploads/') !== false) {
            $id = attachment_url_to_postid(preg_replace('/-\d+x\d+(?=\.\w+$)/', '', $u[1]));
            $meta = $id ? wp_get_attachment_metadata($id) : null;
            if ($meta && !empty($meta['width']) && !empty($meta['height'])) {
                if (preg_match('/\swidth=["\']?(\d+)/i', $tag, $w)) {  // ja tem largura: calcula a altura na mesma proporcao
                    $tag = preg_replace('/<img\b/i', '<img height="' . (int) round($w[1] * $meta['height'] / $meta['width']) . '"', $tag, 1);
                } else {
                    $tag = preg_replace('/<img\b/i', '<img width="' . (int) $meta['width'] . '" height="' . (int) $meta['height'] . '"', $tag, 1);
                }
            }
        }
        if ($n === 1 && strpos($tag, 'fetchpriority') === false) {
            $tag = preg_replace('/\sloading=["\']lazy["\']/i', '', $tag);
            $tag = preg_replace('/<img\b/i', '<img fetchpriority="high"', $tag, 1);
        } elseif (stripos($tag, 'loading=') === false) {
            $tag = preg_replace('/<img\b/i', '<img loading="lazy"', $tag, 1);
        }
        return $tag;
    }, $c);
}, 30);
add_action('wp_head', function () {  // foto do topo do post: o navegador baixa primeiro (e a maior parte do "LCP")
    if (!is_singular() || !has_post_thumbnail()) return;
    $id = get_post_thumbnail_id();
    $src = wp_get_attachment_image_src($id, 'large');
    if (!$src) return;
    $set = wp_get_attachment_image_srcset($id, 'large');
    echo '<link rel="preload" as="image" href="' . esc_url($src[0]) . '"' . ($set ? ' imagesrcset="' . esc_attr($set) . '" imagesizes="(max-width: 700px) 100vw, 700px"' : '') . ' fetchpriority="high">';
}, 1);
add_action('wp_head', function () {
    if (function_exists('wp_is_block_theme') && wp_is_block_theme() && get_stylesheet() === 'twentytwentyfive') {
        echo '<link rel="preload" href="' . esc_url(get_theme_file_uri('assets/fonts/manrope/Manrope-VariableFont_wght.woff2')) . '" as="font" type="font/woff2" crossorigin>';
    }
}, 2);
// emojis do WordPress: script que nenhum site usa
add_action('init', function () {
    remove_action('wp_head', 'print_emoji_detection_script', 7);
    remove_action('wp_print_styles', 'print_emoji_styles');
});

// 10) Textos do tema no idioma do site (o tema so vem em ingles): "View Post" -> "Weiterlesen" etc.
if (!function_exists('bap_traducoes')) {
function bap_traducoes() {
    static $t = null, $calculando = false;
    if ($t !== null) return $t;
    if ($calculando) return array();   // evita laco infinito (a traducao chamando a traducao)
    $calculando = true;
    $de = array('Search for:' => 'Suchen nach:', 'Search' => 'Suchen', 'Browsing Category' => 'Kategorie', 'Browsing Tag' => 'Schlagwort',
        'View Post' => 'Weiterlesen', 'Read More' => 'Weiterlesen', 'Read more' => 'Weiterlesen', 'Continue Reading' => 'Weiterlesen',
        'Next' => 'Weiter', 'Previous' => 'Zurück', 'Next Post' => 'Nächster Beitrag', 'Previous Post' => 'Vorheriger Beitrag',
        'Related Tags' => 'Schlagwörter', 'Tags' => 'Schlagwörter', 'You May Also Like' => 'Das könnte Sie auch interessieren',
        'You may also like' => 'Das könnte Sie auch interessieren', 'Related Posts' => 'Ähnliche Beiträge', 'Search Results' => 'Suchergebnisse',
        'Enter your search topic' => 'Wonach suchen Sie?', 'Page not found' => 'Seite nicht gefunden', 'Nothing Found' => 'Nichts gefunden',
        'Back to Home' => 'Zur Startseite', 'Back to homepage' => 'Zur Startseite', 'Categories' => 'Kategorien', 'Recent Posts' => 'Aktuelle Beiträge',
        'Older Posts' => 'Ältere Beiträge', 'Newer Posts' => 'Neuere Beiträge', 'Load More' => 'Mehr laden', 'Menu' => 'Menü', 'Close' => 'Schließen',
        'Share' => 'Teilen', 'Comments' => 'Kommentare', 'Leave a comment' => 'Kommentar schreiben', 'Trending' => 'Beliebt', 'Latest' => 'Neueste',
        'Popular' => 'Beliebt', 'Subscribe' => 'Abonnieren', 'Follow' => 'Folgen', 'min read' => 'Min. Lesezeit', 'Posted in' => 'Veröffentlicht in',
        'Sorry, but nothing matched your search terms. Please try again with some different keywords.' => 'Leider wurde nichts gefunden. Bitte versuchen Sie es mit anderen Suchbegriffen.',
        'It looks like nothing was found at this location. Maybe try a search?' => 'Hier wurde leider nichts gefunden. Vielleicht hilft die Suche?',
        '%s posts' => '%s Beiträge', '%s post' => '%s Beitrag', '%d posts' => '%d Beiträge', '%d post' => '%d Beitrag');
    $es = array('Search for:' => 'Buscar:', 'Search' => 'Buscar', 'Browsing Category' => 'Categoría', 'Browsing Tag' => 'Etiqueta',
        'View Post' => 'Leer más', 'Read More' => 'Leer más', 'Read more' => 'Leer más', 'Continue Reading' => 'Seguir leyendo',
        'Next' => 'Siguiente', 'Previous' => 'Anterior', 'Next Post' => 'Siguiente artículo', 'Previous Post' => 'Artículo anterior',
        'Related Tags' => 'Etiquetas', 'Tags' => 'Etiquetas', 'You May Also Like' => 'También te puede interesar', 'You may also like' => 'También te puede interesar',
        'Related Posts' => 'Artículos relacionados', 'Search Results' => 'Resultados de búsqueda', 'Enter your search topic' => '¿Qué estás buscando?',
        'Page not found' => 'Página no encontrada', 'Nothing Found' => 'No se encontró nada', 'Back to Home' => 'Volver al inicio', 'Back to homepage' => 'Volver al inicio',
        'Categories' => 'Categorías', 'Recent Posts' => 'Artículos recientes', 'Older Posts' => 'Artículos anteriores', 'Newer Posts' => 'Artículos más recientes',
        'Load More' => 'Cargar más', 'Menu' => 'Menú', 'Close' => 'Cerrar', 'Share' => 'Compartir', 'Comments' => 'Comentarios', 'Leave a comment' => 'Deja un comentario',
        'Trending' => 'Tendencias', 'Latest' => 'Lo más nuevo', 'Popular' => 'Populares', 'Subscribe' => 'Suscribirse', 'Follow' => 'Seguir', 'min read' => 'min de lectura',
        'Posted in' => 'Publicado en',
        'Sorry, but nothing matched your search terms. Please try again with some different keywords.' => 'No encontramos resultados. Intenta con otras palabras.',
        'It looks like nothing was found at this location. Maybe try a search?' => 'No encontramos esta página. ¿Quieres buscar?',
        '%s posts' => '%s artículos', '%s post' => '%s artículo', '%d posts' => '%d artículos', '%d post' => '%d artículo');
    $fr = array('Search for:' => 'Rechercher :', 'Search' => 'Rechercher', 'Browsing Category' => 'Catégorie', 'Browsing Tag' => 'Mot-clé',
        'View Post' => 'Lire la suite', 'Read More' => 'Lire la suite', 'Read more' => 'Lire la suite', 'Continue Reading' => 'Lire la suite',
        'Next' => 'Suivant', 'Previous' => 'Précédent', 'Next Post' => 'Article suivant', 'Previous Post' => 'Article précédent',
        'Related Tags' => 'Mots-clés', 'Tags' => 'Mots-clés', 'You May Also Like' => 'Vous aimerez aussi', 'You may also like' => 'Vous aimerez aussi',
        'Related Posts' => 'Articles similaires', 'Search Results' => 'Résultats de recherche', 'Enter your search topic' => 'Que recherchez-vous ?',
        'Page not found' => 'Page introuvable', 'Nothing Found' => 'Aucun résultat', 'Back to Home' => 'Retour à l’accueil', 'Back to homepage' => 'Retour à l’accueil',
        'Categories' => 'Catégories', 'Recent Posts' => 'Articles récents', 'Older Posts' => 'Articles plus anciens', 'Newer Posts' => 'Articles plus récents',
        'Load More' => 'Voir plus', 'Menu' => 'Menu', 'Close' => 'Fermer', 'Share' => 'Partager', 'Comments' => 'Commentaires', 'Leave a comment' => 'Laisser un commentaire',
        'Trending' => 'Tendances', 'Latest' => 'Récents', 'Popular' => 'Populaires', 'Subscribe' => 'S’abonner', 'Follow' => 'Suivre', 'min read' => 'min de lecture',
        'Posted in' => 'Publié dans',
        '%s posts' => '%s articles', '%s post' => '%s article', '%d posts' => '%d articles', '%d post' => '%d article');
    $loc = (string) get_option('WPLANG');
    if (!$loc) { $u = parse_url(home_url(), PHP_URL_HOST); $loc = preg_match('/\.de$/', $u) ? 'de' : (preg_match('/\.mx$|\.es$/', $u) ? 'es' : (preg_match('/\.fr$/', $u) ? 'fr' : 'en')); }
    $lang = strtolower(substr($loc, 0, 2));
    $t = $lang === 'de' ? $de : ($lang === 'es' ? $es : ($lang === 'fr' ? $fr : array()));
    return $t;
}
}
if (!is_admin()) {
    add_filter('gettext', function ($tr, $text) { $m = bap_traducoes(); return ($tr === $text && isset($m[$text])) ? $m[$text] : $tr; }, 20, 2);
    add_filter('gettext_with_context', function ($tr, $text) { $m = bap_traducoes(); return ($tr === $text && isset($m[$text])) ? $m[$text] : $tr; }, 20, 2);
    add_filter('ngettext', function ($tr, $single, $plural, $n) { $m = bap_traducoes(); $k = $n == 1 ? $single : $plural;
        return ($tr === $k && isset($m[$k])) ? $m[$k] : $tr; }, 20, 4);
}
// reserva: textos que o tema escreve direto no HTML (sem passar pela traducao)
add_action('wp_footer', function () {
    $m = bap_traducoes();
    if (!$m) return;
    $simples = array();
    foreach ($m as $en => $loc) if (strpos($en, '%') === false) $simples[$en] = $loc;
    $plural = isset($m['%s posts']) ? array($m['%s post'], $m['%s posts']) : null;
    ?>
    <script>
    (function(){var M=<?php echo wp_json_encode($simples); ?>,P=<?php echo wp_json_encode($plural); ?>;
      function tr(root){var w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT),n,list=[];while(n=w.nextNode())list.push(n);
        list.forEach(function(n){if(n.parentElement&&n.parentElement.closest('.entry-content,script,style,textarea'))return;var s=n.nodeValue,t=s.trim();if(!t)return;
          if(M[t]){n.nodeValue=s.replace(t,M[t]);return}
          var m=t.match(/^(\d+)\s+posts?$/i);if(m&&P){n.nodeValue=s.replace(t,m[1]+' '+(m[1]==='1'?P[0]:P[1]).replace(/%s\s*/,''));}});
        root.querySelectorAll('[placeholder],[aria-label],input[type=submit][value]').forEach(function(e){['placeholder','aria-label','value'].forEach(function(a){var v=e.getAttribute(a);if(v&&M[v.trim()])e.setAttribute(a,M[v.trim()])})});}
      tr(document.body);
    })();
    </script>
    <?php
}, 5);
// 9e) Velocidade automatica: o sistema liga estas correcoes conforme o que o PageSpeed apontar
function bap_vel($k) { $o = get_option('bap_vel', array()); return is_array($o) && !empty($o[$k]); }
function bap_vel_htaccess($on) {
    $f = ABSPATH . '.htaccess';
    if (!function_exists('insert_with_markers')) require_once ABSPATH . 'wp-admin/includes/misc.php';
    if (!file_exists($f) || !is_writable($f)) return 'sem permissao no .htaccess';
    $l = $on ? array(
        '<IfModule mod_expires.c>', 'ExpiresActive On',
        'ExpiresByType text/css "access plus 1 year"', 'ExpiresByType application/javascript "access plus 1 year"',
        'ExpiresByType text/javascript "access plus 1 year"', 'ExpiresByType image/webp "access plus 1 year"',
        'ExpiresByType image/avif "access plus 1 year"', 'ExpiresByType image/jpeg "access plus 1 year"',
        'ExpiresByType image/png "access plus 1 year"', 'ExpiresByType image/gif "access plus 1 year"',
        'ExpiresByType image/svg+xml "access plus 1 year"', 'ExpiresByType image/x-icon "access plus 1 year"',
        'ExpiresByType font/woff2 "access plus 1 year"', 'ExpiresByType font/woff "access plus 1 year"',
        'ExpiresByType font/ttf "access plus 1 year"', 'ExpiresByType application/font-woff2 "access plus 1 year"',
        '</IfModule>', '<IfModule mod_headers.c>',
        '<FilesMatch "\.(css|js|woff2?|ttf|otf|eot|svg|webp|avif|jpe?g|png|gif|ico)$">',
        'Header set Cache-Control "public, max-age=31536000"', '</FilesMatch>', '</IfModule>') : array();
    return insert_with_markers($f, 'BAP-Cache', $l) ? 'ok' : 'falhou';
}
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/velocidade', array(
        'methods' => 'POST', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($r) {
            $o = get_option('bap_vel', array());
            if (!is_array($o)) $o = array();
            foreach (array('cache_estatico', 'defer_js', 'sem_gravatar') as $k) {
                $v = $r->get_param($k);
                if ($v !== null) $o[$k] = (bool) $v;
            }
            update_option('bap_vel', $o, false);
            $ht = bap_vel_htaccess(!empty($o['cache_estatico']));
            if (function_exists('bap_limpar_cache')) bap_limpar_cache();
            return array('ok' => true, 'vel' => $o, 'htaccess' => $ht);
        },
    ));
});
// scripts do tema/plugins com defer (menos o jQuery, de que scripts no meio da pagina dependem)
add_filter('script_loader_tag', function ($tag, $h, $src) {
    if (is_admin() || !bap_vel('defer_js') || in_array($h, array('jquery', 'jquery-core', 'jquery-migrate'), true)) return $tag;
    if (strpos($tag, ' defer') !== false || strpos($tag, ' async') !== false || strpos($tag, 'type="module"') !== false) return $tag;
    $ws = wp_scripts();
    if (!empty($ws->get_data($h, 'after'))) return $tag; // tem codigo logo depois que usa o script: nao adia
    return preg_replace('/<script\s/i', '<script defer ', $tag, 1);
}, 10, 3);
// sem avatares do Gravatar no site (pedido externo que atrasa e nao aparece autor)
add_filter('pre_option_show_avatars', function ($v) { return (!is_admin() && bap_vel('sem_gravatar')) ? '0' : $v; });


// 9) Tema: instala/ativa um tema do wordpress.org, grava ajustes, CSS do modelo de design, menu e rodape
//    So administradores. Usado pela acao "tema" do sistema (modelos em config/temas).
add_action('wp_head', function () {
    $css = get_option('bap_tema_css', '');
    if ($css) echo '<style id="bap-tema">' . $css . '</style>' . "\n";
}, 99);
add_filter('generate_copyright', function ($c) {
    $t = get_option('bap_tema_rodape', '');
    return $t ? wp_kses_post($t) : $c;
});
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/tema', array(
        'methods' => 'POST',
        'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => 'bap_tema_aplicar',
    ));
});
function bap_tema_aplicar($req) {
    $slug = sanitize_key((string) ($req->get_param('slug') ?: 'generatepress'));
    $passos = array();
    require_once ABSPATH . 'wp-admin/includes/file.php';
    require_once ABSPATH . 'wp-admin/includes/theme.php';
    require_once ABSPATH . 'wp-admin/includes/class-wp-upgrader.php';
    if (!class_exists('WP_Ajax_Upgrader_Skin')) require_once ABSPATH . 'wp-admin/includes/class-wp-ajax-upgrader-skin.php';
    $tema = wp_get_theme($slug);
    if (!$tema->exists()) {
        WP_Filesystem();
        $api = themes_api('theme_information', array('slug' => $slug, 'fields' => array('sections' => false)));
        if (is_wp_error($api)) return new WP_Error('bap_tema_api', 'Tema nao encontrado no wordpress.org: ' . $api->get_error_message(), array('status' => 400));
        $skin = new WP_Ajax_Upgrader_Skin();
        $up = new Theme_Upgrader($skin);
        $r = $up->install($api->download_link);
        if (is_wp_error($r) || !$r) {
            $msg = is_wp_error($r) ? $r->get_error_message() : implode(' | ', array_map('strval', (array) $skin->get_errors()->get_error_messages()));
            return new WP_Error('bap_tema_install', 'Falha ao instalar o tema: ' . $msg, array('status' => 500));
        }
        wp_clean_themes_cache();
        $tema = wp_get_theme($slug);
        if (!$tema->exists()) return new WP_Error('bap_tema_install', 'Tema instalado mas nao encontrado', array('status' => 500));
        $passos[] = 'tema instalado: ' . $tema->get('Name') . ' ' . $tema->get('Version');
    } else {
        $passos[] = 'tema ja instalado: ' . $tema->get('Name') . ' ' . $tema->get('Version');
    }
    if (get_stylesheet() !== $slug) { switch_theme($slug); $passos[] = 'tema ativado'; }
    // ajustes do tema (GeneratePress guarda tudo em generate_settings)
    $gp = $req->get_param('settings');
    if (is_array($gp) && $gp) {
        $atual = get_option('generate_settings', array());
        if (!is_array($atual)) $atual = array();
        update_option('generate_settings', array_merge($atual, $gp));
        $passos[] = 'ajustes do tema gravados (' . count($gp) . ')';
    }
    $css = $req->get_param('css');
    if (is_string($css)) { update_option('bap_tema_css', wp_strip_all_tags($css), false); $passos[] = 'CSS do modelo gravado (' . strlen($css) . ' bytes)'; }
    $rod = $req->get_param('rodape');
    if (is_string($rod)) update_option('bap_tema_rodape', $rod, false);
    $modelo = $req->get_param('modelo');
    if ($modelo) update_option('bap_tema_modelo', sanitize_text_field((string) $modelo), false);
    // idioma do WordPress (datas, "Uncategorized", etc.) igual ao idioma do site
    $loc = $req->get_param('locale');
    if (is_string($loc) && preg_match('/^[a-z]{2,3}(_[A-Z]{2})?$/', $loc)) {
        if ($loc === 'en_US') { update_option('WPLANG', ''); $passos[] = 'idioma do WordPress: en_US'; }
        else {
            require_once ABSPATH . 'wp-admin/includes/translation-install.php';
            $ok = function_exists('wp_download_language_pack') ? wp_download_language_pack($loc) : false;
            if ($ok) { update_option('WPLANG', $loc); $passos[] = 'idioma do WordPress: ' . $loc; }
            else $passos[] = 'idioma ' . $loc . ' nao instalado (mantido o atual)';
        }
    }
    // menu principal
    $itens = $req->get_param('menu');
    if (is_array($itens) && $itens) {
        $nome = 'Principal';
        $m = wp_get_nav_menu_object($nome);
        $mid = $m ? $m->term_id : wp_create_nav_menu($nome);
        if (!is_wp_error($mid)) {
            foreach ((array) wp_get_nav_menu_items($mid) as $it) wp_delete_post($it->ID, true);
            foreach ($itens as $i => $it) {
                if (empty($it['titulo']) || empty($it['url'])) continue;
                wp_update_nav_menu_item($mid, 0, array(
                    'menu-item-title' => sanitize_text_field($it['titulo']), 'menu-item-url' => esc_url_raw($it['url']),
                    'menu-item-type' => 'custom', 'menu-item-status' => 'publish', 'menu-item-position' => $i + 1));
            }
            $loc = get_theme_mod('nav_menu_locations', array());
            if (!is_array($loc)) $loc = array();
            $loc['primary'] = $mid;
            set_theme_mod('nav_menu_locations', $loc);
            $passos[] = 'menu principal com ' . count($itens) . ' itens';
        }
    }
    // limpa o conteudo de exemplo do WordPress (so se ainda for o padrao)
    if ($req->get_param('limpar_exemplo')) {
        foreach (array('hello-world' => 'post', 'sample-page' => 'page') as $s => $tp) {
            $q = get_posts(array('name' => $s, 'post_type' => $tp, 'post_status' => 'any', 'numberposts' => 1));
            if ($q && (strpos((string) $q[0]->post_content, 'Welcome to WordPress') !== false || strpos((string) $q[0]->post_content, 'Bem-vindo') !== false || strpos((string) $q[0]->post_content, 'Boas-vindas') !== false || strpos((string) $q[0]->post_content, 'página de exemplo') !== false
                || strpos((string) $q[0]->post_content, 'This is an example') !== false || strpos((string) $q[0]->post_content, 'Este é um exemplo') !== false)) {
                wp_delete_post($q[0]->ID, true); $passos[] = 'removido conteudo de exemplo: ' . $s;
            }
        }
    }
    if (function_exists('bap_limpar_cache')) bap_limpar_cache();
    return array('ok' => true, 'tema' => get_stylesheet(), 'passos' => $passos);
}


// 10) Logo: coloca a logomarca no topo, tira o nome do site (so a logo) e define o icone do site. So administradores.
add_action('wp_head', function () {
    if (!get_option('bap_logo_ativa')) return;
    $h = (int) get_option('bap_logo_altura', 46);
    $css = '.site-description,.wp-block-site-tagline,.navbar-text.site-description{display:none!important}'
        . '.site-logo img,.header-image,.custom-logo,.wp-block-site-logo img{max-height:' . $h . 'px!important;width:auto!important;height:auto}'
        . '.wp-block-site-logo{line-height:0}.site-branding .site-logo,.site-logo a{display:inline-flex;align-items:center}';
    $id = (int) get_option('bap_logo_id', 0);
    if (get_option('bap_logo_modo') === 'fundo' && $id) {
        // tema sem suporte a logo: a imagem vira o fundo do proprio link do nome do site (mesmo endereco, mesmo SEO)
        $m = wp_get_attachment_metadata($id);
        $w = !empty($m['width']) ? (int) $m['width'] : 600; $hh = !empty($m['height']) ? (int) $m['height'] : 150;
        $largura = (int) round($h * $w / max(1, $hh));
        $css .= 'a.site-title,.site-title>a,a.navbar-brand.site-title,.site-branding .site-title a{display:block!important;width:' . $largura . 'px;max-width:62vw;height:' . $h
            . 'px;font-size:0!important;line-height:0!important;color:transparent!important;background:url(' . esc_url(wp_get_attachment_url($id)) . ') no-repeat left center/contain!important;overflow:hidden}';
    } else {
        $css .= '.site-title,.main-title,.wp-block-site-title{display:none!important}';
    }
    echo '<style id="bap-logo">' . $css . '</style>' . "\n";
}, 98);
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/logo', array(
        'methods' => 'POST',
        'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($req) {
            $id = (int) $req->get_param('logo_id');
            $ic = (int) $req->get_param('icone_id');
            $passos = array();
            if ($id) {
                set_theme_mod('custom_logo', $id);
                update_option('site_logo', $id);
                update_option('bap_logo_ativa', 1, false);
                update_option('bap_logo_id', $id, false);
                update_option('bap_logo_modo', $req->get_param('modo') === 'fundo' ? 'fundo' : 'nativo', false);
                update_option('bap_logo_altura', max(24, min(120, (int) ($req->get_param('altura') ?: 46))), false);
                if (get_stylesheet() === 'generatepress') {
                    $gp = get_option('generate_settings', array());
                    if (!is_array($gp)) $gp = array();
                    $gp['hide_title'] = true; $gp['hide_tagline'] = true;
                    update_option('generate_settings', $gp);
                }
                $passos[] = 'logo definida (anexo ' . $id . ')';
            }
            if ($ic) { update_option('site_icon', $ic); $passos[] = 'icone do site definido'; }
            if (function_exists('bap_limpar_cache')) bap_limpar_cache();
            return array('ok' => true, 'tema' => get_stylesheet(), 'passos' => $passos);
        },
    ));
});


// 11) SEO/leitura: linha "Atualizado em + tempo de leitura" no topo do post, trilha (BreadcrumbList) e
//     dados do site (WebSite + Organization) na home. Sem imagem e sem fonte externa (nao pesa).
add_filter('the_content', function ($c) {
    if (!is_singular('post') || !in_the_loop() || !is_main_query()) return $c;
    $loc = strtolower(substr(get_locale(), 0, 2));
    $t = array(
        'pt' => array('Atualizado em', 'min de leitura'), 'de' => array('Aktualisiert am', 'Min. Lesezeit'),
        'es' => array('Actualizado el', 'min de lectura'), 'fr' => array('Mis à jour le', 'min de lecture'),
        'en' => array('Updated', 'min read'),
    );
    $x = isset($t[$loc]) ? $t[$loc] : $t['en'];
    $palavras = str_word_count(wp_strip_all_tags($c));
    $min = max(1, (int) round($palavras / 220));
    $data = get_the_modified_date('Y-m-d');
    $txt = date_i18n(get_option('date_format'), strtotime($data));
    $linha = '<p class="bap-meta"><time datetime="' . esc_attr($data) . '">' . esc_html($x[0] . ' ' . $txt) . '</time> · ' . (int) $min . ' ' . esc_html($x[1]) . '</p>';
    return $linha . $c;
}, 5);

add_action('wp_head', function () {
    echo '<style>.bap-meta{font-size:.85rem;color:#5f6f66;margin:0 0 14px}</style>' . "\n";
    if (is_singular('post')) {
        $cats = get_the_category();
        $itens = array(array('@type' => 'ListItem', 'position' => 1, 'name' => get_bloginfo('name'), 'item' => home_url('/')));
        if (!empty($cats)) $itens[] = array('@type' => 'ListItem', 'position' => 2, 'name' => $cats[0]->name, 'item' => get_category_link($cats[0]->term_id));
        $itens[] = array('@type' => 'ListItem', 'position' => count($itens) + 1, 'name' => get_the_title(), 'item' => get_permalink());
        echo '<script type="application/ld+json">' . wp_json_encode(array('@context' => 'https://schema.org', '@type' => 'BreadcrumbList', 'itemListElement' => $itens), JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES) . "</script>\n";
    }
    if (is_front_page()) {
        $logo = get_theme_mod('custom_logo') ? wp_get_attachment_image_url(get_theme_mod('custom_logo'), 'full') : '';
        $org = array('@type' => 'Organization', 'name' => get_bloginfo('name'), 'url' => home_url('/'));
        if ($logo) $org['logo'] = $logo;
        echo '<script type="application/ld+json">' . wp_json_encode(array('@context' => 'https://schema.org', '@graph' => array(
            apply_filters('bap_website_schema', array('@type' => 'WebSite', 'name' => get_bloginfo('name'), 'url' => home_url('/'), 'inLanguage' => get_bloginfo('language'),
                  'potentialAction' => array('@type' => 'SearchAction', 'target' => home_url('/?s={q}'), 'query-input' => 'required name=q'))),
            $org)), JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES) . "</script>\n";
    }
}, 20);

// ---------------------------------------------------------------------------------------------
// 12. Aparencia nos buscadores (Google/Bing): titulo e descricao da home, imagem de compartilhamento (miniatura),
//     Open Graph/Twitter quando nenhum plugin de SEO cuida disso, e nome do site no schema.
// ---------------------------------------------------------------------------------------------
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/serp', array(
        'methods' => 'POST', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($req) {
            $b = $req->get_json_params();
            $dados = array(
                'titulo' => sanitize_text_field($b['titulo'] ?? ''), 'descricao' => sanitize_text_field($b['descricao'] ?? ''),
                'og_id' => (int) ($b['og_id'] ?? 0), 'nome' => sanitize_text_field($b['nome'] ?? ''),
            );
            update_option('bap_serp', $dados, false);
            $passos = array('dados salvos');
            $og = $dados['og_id'] ? wp_get_attachment_image_url($dados['og_id'], 'full') : '';
            if (defined('RANK_MATH_VERSION') || class_exists('RankMath')) {
                $o = get_option('rank-math-options-titles', array());
                if (!is_array($o)) $o = array();
                if ($dados['titulo']) $o['homepage_title'] = $dados['titulo'];
                if ($dados['descricao']) $o['homepage_description'] = $dados['descricao'];
                if ($og) { $o['open_graph_image'] = $og; $o['open_graph_image_id'] = $dados['og_id']; }
                update_option('rank-math-options-titles', $o);
                $g = get_option('rank-math-options-general', array());
                if (is_array($g)) { $g['twitter_card_type'] = 'summary_large_image'; update_option('rank-math-options-general', $g); }
                $passos[] = 'Rank Math: titulo, descricao e imagem da home definidos';
            }
            if (function_exists('aioseo')) {
                try {
                    $a = aioseo();
                    if ($dados['titulo']) $a->options->searchAppearance->global->siteTitle = $dados['titulo'];
                    if ($dados['descricao']) $a->options->searchAppearance->global->metaDescription = $dados['descricao'];
                    if ($og) {
                        $a->options->social->facebook->general->defaultImagePosts = $og;
                        $a->options->social->twitter->general->defaultImagePosts = $og;
                        $a->options->social->twitter->general->defaultCardType = 'summary_large_image';
                    }
                    $a->options->save();
                    $passos[] = 'All in One SEO: titulo, descricao e imagem da home definidos';
                } catch (\Throwable $e) { $passos[] = 'All in One SEO: ' . substr($e->getMessage(), 0, 120); }
            }
            $pf = (get_option('show_on_front') === 'page') ? (int) get_option('page_on_front') : 0;
            if ($pf) {
                foreach (array('rank_math_title' => $dados['titulo'], 'rank_math_description' => $dados['descricao'], '_yoast_wpseo_title' => $dados['titulo'], '_yoast_wpseo_metadesc' => $dados['descricao']) as $k => $v) { if ($v) update_post_meta($pf, $k, $v); }
                $passos[] = 'pagina inicial estatica: titulo e descricao definidos';
            }
            if (function_exists('bap_limpar_cache')) { bap_limpar_cache(); $passos[] = 'cache limpo'; }
            if ($dados['descricao'] && (get_option('blogdescription') === '' || get_option('blogdescription') === 'Just another WordPress site')) {
                update_option('blogdescription', mb_substr($dados['descricao'], 0, 90)); $passos[] = 'slogan do site definido';
            }
            return array('ok' => true, 'passos' => $passos);
        },
    ));
});

function bap_serp_tem_plugin_seo() {
    return defined('RANK_MATH_VERSION') || defined('WPSEO_VERSION') || defined('AIOSEO_VERSION') || class_exists('RankMath');
}

add_filter('pre_get_document_title', function ($t) {
    $s = get_option('bap_serp');
    if (is_array($s) && !empty($s['titulo']) && is_front_page() && !bap_serp_tem_plugin_seo()) return $s['titulo'];
    return $t;
}, 20);

add_action('wp_head', function () {
    if (bap_serp_tem_plugin_seo()) return;
    $s = get_option('bap_serp');
    if (!is_array($s)) $s = array();
    $titulo = wp_get_document_title();
    $desc = '';
    $img = '';
    $tipo = 'website';
    $url = home_url('/');
    if (is_front_page()) {
        $desc = $s['descricao'] ?? get_bloginfo('description');
    } elseif (is_singular()) {
        $p = get_queried_object();
        $desc = has_excerpt($p) ? get_the_excerpt($p) : wp_trim_words(wp_strip_all_tags(strip_shortcodes($p->post_content)), 28, '');
        $tipo = 'article';
        $url = get_permalink($p);
        if (has_post_thumbnail($p)) $img = get_the_post_thumbnail_url($p, 'full');
    }
    if (!$img && !empty($s['og_id'])) $img = wp_get_attachment_image_url((int) $s['og_id'], 'full');
    $desc = trim(preg_replace('/\s+/', ' ', (string) $desc));
    if ($desc && mb_strlen($desc) > 158) $desc = mb_substr($desc, 0, 155) . '...';
    if ($desc && (!is_singular() || is_front_page())) echo '<meta name="description" content="' . esc_attr($desc) . '">' . "\n";
    echo '<meta property="og:locale" content="' . esc_attr(get_locale()) . '">' . "\n";
    echo '<meta property="og:type" content="' . esc_attr($tipo) . '">' . "\n";
    echo '<meta property="og:title" content="' . esc_attr($titulo) . '">' . "\n";
    if ($desc) echo '<meta property="og:description" content="' . esc_attr($desc) . '">' . "\n";
    echo '<meta property="og:url" content="' . esc_url($url) . '">' . "\n";
    echo '<meta property="og:site_name" content="' . esc_attr(get_bloginfo('name')) . '">' . "\n";
    if ($img) {
        echo '<meta property="og:image" content="' . esc_url($img) . '">' . "\n";
        echo '<meta name="twitter:card" content="summary_large_image">' . "\n";
        echo '<meta name="twitter:image" content="' . esc_url($img) . '">' . "\n";
    }
}, 3);

// descricao dos posts sem plugin de SEO e sem a descricao preenchida
add_action('wp_head', function () {
    if (bap_serp_tem_plugin_seo() || !is_singular('post')) return;
    $p = get_queried_object();
    $d = get_post_meta($p->ID, 'rank_math_description', true);
    if (!$d) $d = has_excerpt($p) ? get_the_excerpt($p) : wp_trim_words(wp_strip_all_tags(strip_shortcodes($p->post_content)), 28, '');
    $d = trim(preg_replace('/\s+/', ' ', (string) $d));
    if ($d) echo '<meta name="description" content="' . esc_attr(mb_substr($d, 0, 158)) . '">' . "\n";
}, 4);

// favicon em varios tamanhos e Apple touch icon a partir do icone do site (o Google pede multiplo de 48 px)
add_filter('site_icon_image_sizes', function ($s) { return array_unique(array_merge((array) $s, array(48, 96, 144, 192, 512))); });

// o nome do site e o nome alternativo no schema WebSite (o Google mostra o nome ao lado do icone)
add_filter('bap_website_schema', function ($w) {
    $s = get_option('bap_serp');
    if (is_array($s) && !empty($s['nome'])) { $w['name'] = $s['nome']; $w['alternateName'] = preg_replace('#^https?://(www\.)?#', '', untrailingslashit(home_url('/'))); }
    return $w;
});

// All in One SEO: garante titulo/descricao da home mesmo se as opcoes dele nao pegarem
add_filter('aioseo_title', function ($t) {
    $s = get_option('bap_serp');
    return (is_array($s) && !empty($s['titulo']) && is_front_page()) ? $s['titulo'] : $t;
}, 99);
add_filter('aioseo_description', function ($d) {
    $s = get_option('bap_serp');
    return (is_array($s) && !empty($s['descricao']) && is_front_page()) ? $s['descricao'] : $d;
}, 99);


// ---------------------------------------------------------------------------------------------
// 13. Sites de aluguel: barra fina e fixa no topo (WhatsApp + Ligar) em todas as paginas, com eventos no Google Analytics.
//     Quando ela esta ligada, saem a faixa grande do inicio do artigo, a barra inferior e o botao flutuante (menos poluicao).
// ---------------------------------------------------------------------------------------------
function bap_barra_topo_ativa() {
    $l = function_exists('bap_lead_cfg') ? bap_lead_cfg() : array();
    if (empty($l['ativo']) || empty($l['whatsapp'])) return false;
    if (isset($l['barra_topo'])) return (bool) $l['barra_topo'];
    return !empty($l['modo_servico']);
}
function bap_barra_topo_html() {
    $l = bap_lead_cfg();
    $serv = trim((string) ($l['servico'] ?? '')); $cid = trim((string) ($l['cidade'] ?? ''));
    $txt = $serv ? ucfirst($serv) . ($cid ? ' em ' . $cid : '') : (string) ($l['empresa'] ?? 'Atendimento');
    return '<div class="bap-tb" id="bap-tb"><span class="bap-tb-t"><b>' . esc_html($txt) . '</b><i> · atendimento rápido</i></span>'
         . '<span class="bap-tb-b"><a class="w" data-local="topo" href="#bap-wa">💬 WhatsApp</a><a class="t" data-local="topo" href="#bap-tel">📞 Ligar</a></span></div>';
}
add_action('wp_head', function () {
    if (is_admin() || !bap_barra_topo_ativa() || get_query_var('bap_crm')) return;
    echo '<style id="bap-tb-css">.bap-tb{position:fixed;top:0;left:0;right:0;height:46px;z-index:99999;background:#0b3b5c;color:#fff;display:flex;align-items:center;justify-content:space-between;gap:10px;padding:0 14px;'
       . 'font:600 14px/1.1 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 2px 10px rgba(0,0,0,.18)}.bap-tb-t{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.bap-tb-t i{font-style:normal;color:#cfe8fb;font-weight:500}'
       . '.bap-tb-b{display:flex;gap:8px;flex:none}.bap-tb-b a{display:inline-flex;align-items:center;text-decoration:none!important;font-weight:800;font-size:13.5px;border-radius:8px;padding:8px 14px;white-space:nowrap;line-height:1}'
       . '.bap-tb-b .w{background:#25d366;color:#fff!important}.bap-tb-b .t{background:#fff;color:#0b3b5c!important}body{padding-top:46px!important}body.admin-bar .bap-tb{top:32px}'
       . '@media(max-width:782px){body.admin-bar .bap-tb{top:46px}}@media(max-width:520px){.bap-tb{padding:0 10px}.bap-tb-t i{display:none}.bap-tb-b a{padding:8px 11px}}</style>';
}, 63);
add_action('wp_body_open', function () {
    if (is_admin() || !bap_barra_topo_ativa() || get_query_var('bap_crm')) return;
    $GLOBALS['bap_tb_feita'] = true;
    echo bap_barra_topo_html();
}, 5);
add_action('wp_footer', function () {   // temas sem wp_body_open: coloca a barra no inicio do body
    if (is_admin() || !bap_barra_topo_ativa() || get_query_var('bap_crm') || !empty($GLOBALS['bap_tb_feita'])) return;
    echo '<script>(function(){var d=document.createElement("div");d.innerHTML=' . wp_json_encode(bap_barra_topo_html()) . ';document.body.insertBefore(d.firstChild,document.body.firstChild)})();</script>';
}, 1);

// ---------------------------------------------------------------------------------------------
// 14. CRM simples em /crm (so administradores): quem chamou, em que etapa esta e quem fechou venda vindo da busca organica.
// ---------------------------------------------------------------------------------------------
function bap_crm_tabela() { global $wpdb; return $wpdb->prefix . 'bap_crm'; }
add_action('init', function () {
    global $wpdb;
    $lc = bap_lead_cfg();
    if (empty($lc['ativo'])) return;   // CRM so nos sites de aluguel (contato ativo)
    if (get_option('bap_crm_v') !== '3') {
        require_once ABSPATH . 'wp-admin/includes/upgrade.php';
        $t = bap_crm_tabela(); $cs = $wpdb->get_charset_collate();
        dbDelta("CREATE TABLE $t (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, criado DATETIME NOT NULL, atualizado DATETIME NOT NULL,
            nome VARCHAR(120) NOT NULL DEFAULT '', telefone VARCHAR(40) NOT NULL DEFAULT '', canal VARCHAR(20) NOT NULL DEFAULT 'manual',
            etapa VARCHAR(20) NOT NULL DEFAULT 'novo', origem VARCHAR(40) NOT NULL DEFAULT '', meio VARCHAR(40) NOT NULL DEFAULT '',
            pagina VARCHAR(255) NOT NULL DEFAULT '', pagina_entrada VARCHAR(255) NOT NULL DEFAULT '', local VARCHAR(20) NOT NULL DEFAULT '',
            valor DECIMAL(12,2) NOT NULL DEFAULT 0, notas TEXT NULL, fechado_em DATETIME NULL, cid VARCHAR(40) NOT NULL DEFAULT '',
            email VARCHAR(120) NOT NULL DEFAULT '', servico VARCHAR(120) NOT NULL DEFAULT '', tags VARCHAR(255) NOT NULL DEFAULT '',
            prioridade VARCHAR(10) NOT NULL DEFAULT 'normal', proximo DATE NULL, motivo VARCHAR(120) NOT NULL DEFAULT '',
            PRIMARY KEY  (id), KEY etapa (etapa), KEY criado (criado)) $cs;");
        dbDelta("CREATE TABLE {$wpdb->prefix}bap_crm_log (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, lead_id BIGINT UNSIGNED NOT NULL, criado DATETIME NOT NULL,
            tipo VARCHAR(12) NOT NULL DEFAULT 'nota', texto VARCHAR(500) NOT NULL DEFAULT '',
            PRIMARY KEY  (id), KEY lead_id (lead_id)) $cs;");
        update_option('bap_crm_v', '3', false);
    }
    add_rewrite_tag('%bap_crm%', '([^&]+)');
    add_rewrite_rule('^crm/?$', 'index.php?bap_crm=1', 'top');
    add_rewrite_rule('^stats/?$', 'index.php?bap_crm=stats', 'top');
    if (get_option('bap_crm_rw') !== '2') { flush_rewrite_rules(false); update_option('bap_crm_rw', '2', false); }
});
function bap_ga4_venda($row) {
    $mid = (string) get_option('bap_ga4', ''); $sec = (string) get_option('bap_ga4_secret', '');
    if (!$mid || !$sec) return 'sem_secret';
    $cid = !empty($row['cid']) ? $row['cid'] : ('crm.' . (int) $row['id']);
    $body = array('client_id' => $cid, 'events' => array(array('name' => 'venda_fechada', 'params' => array(
        'value' => (float) $row['valor'], 'currency' => 'BRL', 'origem' => (string) $row['origem'], 'pagina_entrada' => (string) ($row['pagina_entrada'] ?: wp_parse_url($row['pagina'], PHP_URL_PATH)),
        'engagement_time_msec' => 100))));
    $r = wp_remote_post('https://www.google-analytics.com/mp/collect?measurement_id=' . rawurlencode($mid) . '&api_secret=' . rawurlencode($sec), array('timeout' => 10, 'body' => wp_json_encode($body), 'headers' => array('Content-Type' => 'application/json')));
    return is_wp_error($r) ? 'erro' : (wp_remote_retrieve_response_code($r) < 300 ? 'enviado' : 'recusado');
}
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/ga4-secret', array('methods' => 'POST', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($r) { $v = preg_replace('/[^A-Za-z0-9_\-]/', '', (string) $r->get_param('secret')); update_option('bap_ga4_secret', $v, false); return array('ok' => (bool) $v); }));
});
function bap_crm_log($id, $tipo, $txt) { global $wpdb; $wpdb->insert($wpdb->prefix . 'bap_crm_log', array('lead_id' => (int) $id, 'criado' => current_time('mysql'), 'tipo' => $tipo, 'texto' => mb_substr($txt, 0, 500))); }
function bap_crm_ip() { return substr(md5((isset($_SERVER['REMOTE_ADDR']) ? $_SERVER['REMOTE_ADDR'] : '') . wp_salt()), 0, 12); }
function bap_crm_novo($d) {
    global $wpdb;
    $o = isset($d['origem']) && is_array($d['origem']) ? $d['origem'] : array();
    $row = array(
        'criado' => current_time('mysql'), 'atualizado' => current_time('mysql'),
        'nome' => mb_substr(sanitize_text_field($d['nome'] ?? ''), 0, 120), 'telefone' => mb_substr(sanitize_text_field($d['telefone'] ?? ''), 0, 40),
        'canal' => sanitize_key($d['canal'] ?? 'manual'), 'etapa' => sanitize_key($d['etapa'] ?? 'novo'),
        'origem' => sanitize_key($o['f'] ?? ($d['origem_txt'] ?? '')), 'meio' => sanitize_key($o['m'] ?? ''),
        'pagina' => mb_substr(esc_url_raw($d['pagina'] ?? ''), 0, 255), 'pagina_entrada' => mb_substr(sanitize_text_field($o['p'] ?? ''), 0, 255),
        'local' => sanitize_key($d['local'] ?? ''), 'cid' => preg_replace('/[^0-9.]/', '', (string) ($d['cid'] ?? '')), 'valor' => (float) ($d['valor'] ?? 0), 'notas' => sanitize_textarea_field($d['notas'] ?? ''),
    );
    $wpdb->insert(bap_crm_tabela(), $row);
    return (int) $wpdb->insert_id;
}
function bap_crm_clique_reg($r) {
        $t = sanitize_key((string) $r->get_param('tipo'));
        if (!in_array($t, array('whatsapp', 'telefone'), true)) return;
        $ua = isset($_SERVER['HTTP_USER_AGENT']) ? strtolower((string) $_SERVER['HTTP_USER_AGENT']) : '';
        if ($ua === '' || preg_match('/bot|crawl|spider|headless|curl|wget|python/', $ua)) return;
        $k = 'bap_crm_c_' . bap_crm_ip();
        if (get_transient($k)) return;
        set_transient($k, 1, 1800);
        bap_crm_novo(array('canal' => $t, 'etapa' => 'clique', 'pagina' => (string) $r->get_param('pagina'), 'local' => (string) $r->get_param('local'), 'origem' => $r->get_param('origem'), 'cid' => (string) $r->get_param('cid')));
        return;
}
// cada clique em WhatsApp/telefone vira um registro "clique" (1 por visitante a cada 30 min); o formulario vira lead identificado
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/crm-clique', array('methods' => 'POST', 'permission_callback' => '__return_true', 'callback' => function ($r) { bap_crm_clique_reg($r); return array('ok' => true); }));
    $adm = function () { return bap_crm_autorizado(); };
    register_rest_route('autopilot/v1', '/crm', array('methods' => 'GET', 'permission_callback' => $adm, 'callback' => function () {
        global $wpdb; $t = bap_crm_tabela();
        return array('leads' => $wpdb->get_results("SELECT * FROM $t ORDER BY id DESC LIMIT 1500", ARRAY_A), 'agora' => current_time('mysql'));
    }));
    register_rest_route('autopilot/v1', '/crm', array('methods' => 'POST', 'permission_callback' => $adm, 'callback' => function ($r) {
        global $wpdb; $t = bap_crm_tabela(); $d = $r->get_json_params(); $id = (int) ($d['id'] ?? 0);
        $etapas = array('clique', 'novo', 'contatado', 'orcamento', 'agendado', 'fechado', 'perdido');
        $novo = false;
        if (!$id) { $d['canal'] = sanitize_key($d['canal'] ?? 'manual'); $d['origem'] = array('f' => sanitize_key($d['origem_txt'] ?? ($d['origem'] ?? 'manual')), 'm' => ''); $d['etapa'] = in_array($d['etapa'] ?? '', $etapas, true) ? $d['etapa'] : 'novo'; $id = bap_crm_novo($d); $novo = true; bap_crm_log($id, 'sistema', 'Contato criado manualmente'); }
        $upd = array('atualizado' => current_time('mysql'));
        foreach (array('nome' => 120, 'telefone' => 40, 'email' => 120, 'servico' => 120, 'motivo' => 120) as $k => $n) if (isset($d[$k])) $upd[$k] = mb_substr(sanitize_text_field($d[$k]), 0, $n);
        if (isset($d['notas'])) $upd['notas'] = sanitize_textarea_field($d['notas']);
        if (isset($d['origem']) && is_string($d['origem'])) $upd['origem'] = sanitize_key($d['origem']);
        if (isset($d['canal']) && is_string($d['canal']) && !$novo) $upd['canal'] = sanitize_key($d['canal']);
        if (isset($d['valor'])) $upd['valor'] = (float) $d['valor'];
        if (isset($d['prioridade']) && in_array($d['prioridade'], array('alta', 'normal', 'baixa'), true)) $upd['prioridade'] = $d['prioridade'];
        if (isset($d['proximo'])) $upd['proximo'] = preg_match('/^\d{4}-\d{2}-\d{2}$/', (string) $d['proximo']) ? $d['proximo'] : null;
        if (isset($d['tags'])) { $tg = array(); foreach (explode(',', (string) $d['tags']) as $x) { $x = trim(sanitize_text_field($x)); if ($x !== '' && !in_array($x, $tg, true)) $tg[] = mb_substr($x, 0, 30); } $upd['tags'] = mb_substr(implode(',', array_slice($tg, 0, 10)), 0, 255); }
        $antes = $wpdb->get_row($wpdb->prepare("SELECT etapa FROM $t WHERE id=%d", $id), ARRAY_A);
        if (isset($d['etapa']) && in_array($d['etapa'], $etapas, true)) {
            $upd['etapa'] = $d['etapa'];
            $upd['fechado_em'] = $d['etapa'] === 'fechado' ? ($antes && $antes['etapa'] === 'fechado' ? null : current_time('mysql')) : null;
            if ($d['etapa'] === 'fechado' && $antes && $antes['etapa'] === 'fechado') unset($upd['fechado_em']);
            if ($antes && $antes['etapa'] !== $d['etapa']) bap_crm_log($id, 'etapa', 'Moveu para ' . $d['etapa'] . (!empty($d['motivo']) && $d['etapa'] === 'perdido' ? ' (' . sanitize_text_field($d['motivo']) . ')' : ''));
        }
        $wpdb->update($t, $upd, array('id' => $id));
        if (!empty($d['nota_nova'])) bap_crm_log($id, 'nota', mb_substr(sanitize_text_field($d['nota_nova']), 0, 500));
        if (isset($upd['etapa']) && $upd['etapa'] === 'fechado' && (!$antes || $antes['etapa'] !== 'fechado')) {
            $row = $wpdb->get_row($wpdb->prepare("SELECT * FROM $t WHERE id=%d", $id), ARRAY_A);
            return array('ok' => true, 'id' => $id, 'ga4' => bap_ga4_venda($row));
        }
        return array('ok' => true, 'id' => $id);
    }));
    register_rest_route('autopilot/v1', '/crm-log', array('methods' => 'GET', 'permission_callback' => $adm, 'callback' => function ($r) {
        global $wpdb; return array('log' => $wpdb->get_results($wpdb->prepare("SELECT criado,tipo,texto FROM {$wpdb->prefix}bap_crm_log WHERE lead_id=%d ORDER BY id DESC LIMIT 100", (int) $r->get_param('id')), ARRAY_A));
    }));
    register_rest_route('autopilot/v1', '/crm-apagar', array('methods' => 'POST', 'permission_callback' => $adm, 'callback' => function ($r) {
        global $wpdb; $wpdb->delete(bap_crm_tabela(), array('id' => (int) $r->get_param('id'))); $wpdb->delete($wpdb->prefix . 'bap_crm_log', array('lead_id' => (int) $r->get_param('id'))); return array('ok' => true);
    }));
});
// formulario de orcamento do site -> entra como lead identificado
add_action('bap_lead_recebido', function ($d) { bap_crm_novo(array('nome' => $d['nome'] ?? '', 'telefone' => $d['telefone'] ?? '', 'canal' => 'formulario', 'etapa' => 'novo',
    'pagina' => $d['pagina'] ?? '', 'origem' => $d['origem'] ?? array(), 'notas' => $d['mensagem'] ?? '', 'cid' => $d['cid'] ?? '')); });
add_filter('query_vars', function ($v) { $v[] = 'bap_crm'; return $v; });
function bap_crm_auth() { $a = get_option('bap_crm_auth'); return is_array($a) && !empty($a['u']) && !empty($a['h']) ? $a : null; }
function bap_crm_token($a, $exp) { return hash_hmac('sha256', $a['u'] . '|' . $exp . '|' . substr($a['h'], -16), wp_salt('auth')); }
function bap_crm_cookie_ok() {
    $a = bap_crm_auth(); if (!$a || empty($_COOKIE['bap_crm_s'])) return false;
    $p = explode('|', (string) $_COOKIE['bap_crm_s']);
    if (count($p) !== 3 || (int) $p[1] < time() || !hash_equals($a['u'], $p[0])) return false;
    return hash_equals(bap_crm_token($a, (int) $p[1]), $p[2]);
}
function bap_crm_autorizado() { return current_user_can('manage_options') || bap_crm_cookie_ok(); }
function bap_crm_login_html($erro = '') {
    $l = bap_lead_cfg(); $nome = esc_html((string) ($l['empresa'] ?? get_bloginfo('name')));
    return '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Acesso</title>'
    . '<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,#0b3b5c,#0f5e8c);font:16px system-ui,sans-serif}form{background:#fff;border-radius:16px;padding:26px;width:100%;max-width:340px;box-shadow:0 20px 50px rgba(0,0,0,.3)}'
    . 'h1{margin:0 0 4px;font-size:20px;color:#0b3b5c}p{margin:0 0 16px;color:#5b6b78;font-size:14px}input{width:100%;box-sizing:border-box;padding:12px;margin:5px 0;border:1px solid #cdd8df;border-radius:10px;font:inherit}button{width:100%;padding:13px;margin-top:8px;border:0;border-radius:10px;background:#25d366;color:#fff;font:800 16px system-ui;cursor:pointer}.e{color:#c0392b;font-size:14px;margin:6px 0}</style></head><body>'
    . '<form method="post"><h1>' . $nome . '</h1><p>Entre para ver os resultados.</p>' . ($erro ? '<div class="e">' . esc_html($erro) . '</div>' : '')
    . '<input name="bap_u" placeholder="Usuário" autocomplete="username" autofocus><input name="bap_p" type="password" placeholder="Senha" autocomplete="current-password"><button>Entrar</button></form></body></html>';
}
add_action('template_redirect', function () {
    $q = get_query_var('bap_crm');
    if (!$q) return;
    if (!defined('DONOTCACHEPAGE')) define('DONOTCACHEPAGE', true);
    nocache_headers(); header('X-Robots-Tag: noindex, nofollow'); header('X-LiteSpeed-Cache-Control: no-cache');
    $a = bap_crm_auth();
    if (isset($_GET['sair'])) { setcookie('bap_crm_s', '', array('expires' => time() - 3600, 'path' => '/')); wp_safe_redirect(home_url('/' . ($q === 'stats' ? 'stats' : 'crm') . '/')); exit; }
    if ($a && isset($_POST['bap_u'])) {
        $ip = bap_crm_ip(); $k = 'bap_crm_f_' . $ip; $n = (int) get_transient($k);
        if ($n >= 6) { status_header(429); echo bap_crm_login_html('Muitas tentativas. Aguarde 15 minutos.'); exit; }
        if (hash_equals($a['u'], sanitize_text_field(wp_unslash($_POST['bap_u']))) && wp_check_password((string) wp_unslash($_POST['bap_p'] ?? ''), $a['h'])) {
            $exp = time() + 30 * DAY_IN_SECONDS;
            setcookie('bap_crm_s', $a['u'] . '|' . $exp . '|' . bap_crm_token($a, $exp), array('expires' => $exp, 'path' => '/', 'secure' => is_ssl(), 'httponly' => true, 'samesite' => 'Strict'));
            delete_transient($k); wp_safe_redirect(home_url('/' . ($q === 'stats' ? 'stats' : 'crm') . '/')); exit;
        }
        set_transient($k, $n + 1, 900);
        echo bap_crm_login_html('Usuário ou senha incorretos.'); exit;
    }
    if (!bap_crm_autorizado()) {
        if ($a) { echo bap_crm_login_html(); exit; }
        wp_safe_redirect(wp_login_url(home_url('/' . ($q === 'stats' ? 'stats' : 'crm') . '/'))); exit;
    }
    $ga = (string) get_option('bap_ga4', ''); $l = bap_lead_cfg();
    $cfg = array('api' => esc_url_raw(rest_url('autopilot/v1/crm')), 'del' => esc_url_raw(rest_url('autopilot/v1/crm-apagar')), 'log' => esc_url_raw(rest_url('autopilot/v1/crm-log')), 'dados' => esc_url_raw(rest_url('autopilot/v1/stats-dados')), 'salvar' => esc_url_raw(rest_url('autopilot/v1/stats-cfg')), 'nonce' => wp_create_nonce('wp_rest'),
                 'site' => (string) ($l['empresa'] ?? get_bloginfo('name')), 'ga' => preg_match('/^G-[A-Z0-9]{4,16}$/', $ga) ? $ga : '', 'mp' => (bool) get_option('bap_ga4_secret', ''),
                 'wa' => preg_replace('/\D+/', '', (string) ($l['whatsapp'] ?? '')), 'sair' => (bool) $a);
    echo $q === 'stats' ? bap_stats_pagina($cfg) : bap_crm_pagina($cfg); exit;
});
add_action('rest_api_init', function () {
    $adm = function () { return current_user_can('manage_options'); };
    register_rest_route('autopilot/v1', '/crm-acesso', array('methods' => 'POST', 'permission_callback' => $adm, 'callback' => function ($r) {
        $u = sanitize_text_field((string) $r->get_param('usuario')); $pw = (string) $r->get_param('senha');
        if ($u && $pw) update_option('bap_crm_auth', array('u' => $u, 'h' => wp_hash_password($pw)), false);
        $c = get_option('bap_stats_cfg', array()); if (!is_array($c)) $c = array();
        foreach (array('mensalidade', 'ticket', 'cpc') as $k) if ($r->get_param($k) !== null) $c[$k] = (float) $r->get_param($k);
        update_option('bap_stats_cfg', $c, false);
        return array('ok' => true, 'usuario' => $u ?: (bap_crm_auth()['u'] ?? ''), 'cfg' => $c);
    }));
    register_rest_route('autopilot/v1', '/stats-cfg', array('methods' => 'POST', 'permission_callback' => function () { return bap_crm_autorizado(); }, 'callback' => function ($r) {
        $c = get_option('bap_stats_cfg', array()); if (!is_array($c)) $c = array();
        foreach (array('mensalidade', 'ticket', 'cpc') as $k) if ($r->get_param($k) !== null) $c[$k] = max(0, min(1000000, (float) $r->get_param($k)));
        update_option('bap_stats_cfg', $c, false); return array('ok' => true, 'cfg' => $c);
    }));
    register_rest_route('autopilot/v1', '/stats-dados', array('methods' => 'POST', 'permission_callback' => $adm, 'callback' => function ($r) {
        $d = $r->get_json_params(); if (is_array($d)) update_option('bap_stats_snap', $d, false); return array('ok' => true);
    }));
    register_rest_route('autopilot/v1', '/stats-dados', array('methods' => 'GET', 'permission_callback' => function () { return bap_crm_autorizado(); }, 'callback' => function () {
        global $wpdb; $t = bap_crm_tabela(); $l = bap_lead_cfg(); $v = get_option('bap_visitas', array());
        return array('cfg' => array_merge(array('empresa' => (string) ($l['empresa'] ?? get_bloginfo('name')), 'servico' => (string) ($l['servico'] ?? ''), 'cidade' => (string) ($l['cidade'] ?? ''),
                       'url' => home_url('/')), (array) get_option('bap_stats_cfg', array())),
                     'visitas' => $v, 'snap' => get_option('bap_stats_snap', array()), 'agora' => current_time('mysql'),
                     'leads' => $wpdb->get_results("SELECT id,criado,canal,etapa,origem,meio,pagina,pagina_entrada,local,valor,fechado_em FROM $t ORDER BY id DESC LIMIT 4000", ARRAY_A));
    }));
});
function bap_crm_pagina($cfg) {
    $j = wp_json_encode($cfg);
    return '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>CRM</title>'
    . '<style>*{box-sizing:border-box}body{margin:0;font:15px/1.4 system-ui,-apple-system,Segoe UI,sans-serif;background:#f3f6f8;color:#14212b}header{background:#0b3b5c;color:#fff;padding:14px 16px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}'
    . 'header h1{font-size:18px;margin:0}header select,header button{font:inherit;border-radius:8px;border:0;padding:8px 12px}.btn{background:#25d366;color:#fff;font-weight:800;cursor:pointer}main{padding:14px;max-width:1300px;margin:0 auto}'
    . '.kp{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:14px}.k{background:#fff;border-radius:12px;padding:12px 14px;box-shadow:0 1px 3px rgba(0,0,0,.06)}.k b{display:block;font-size:22px}.k span{color:#5b6b78;font-size:12.5px}'
    . '.pipe{display:grid;grid-template-columns:repeat(6,minmax(240px,1fr));gap:10px;overflow-x:auto;padding-bottom:8px}.col{background:#e8eef2;border-radius:12px;padding:8px;min-height:120px}.col h3{margin:4px 6px 8px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:#41525f;display:flex;justify-content:space-between}'
    . '.c{background:#fff;border-radius:10px;padding:10px;margin-bottom:8px;box-shadow:0 1px 2px rgba(0,0,0,.08)}.c b{display:block}.c small{color:#5b6b78;display:block;word-break:break-all}.tag{display:inline-block;background:#e6f2ff;color:#0b3b5c;border-radius:6px;padding:1px 7px;font-size:11.5px;margin:3px 3px 0 0}.tag.org{background:#e3f8e9;color:#146c34}'
    . '.c select,.c input,.c textarea{width:100%;margin-top:6px;font:inherit;padding:6px;border:1px solid #cdd8df;border-radius:6px}.row{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}.row a,.row button{font:600 12.5px system-ui;border:0;border-radius:6px;padding:6px 9px;text-decoration:none;cursor:pointer;background:#eef2f5;color:#14212b}.row .wa{background:#25d366;color:#fff}'
    . 'h2{font-size:16px;margin:20px 0 8px}table{width:100%;border-collapse:collapse;background:#fff;border-radius:10px;overflow:hidden}td,th{padding:8px 10px;border-bottom:1px solid #edf1f4;text-align:left;font-size:13.5px}th{background:#f7f9fa}'
    . '#m{position:fixed;inset:0;background:rgba(0,0,0,.45);display:none;align-items:center;justify-content:center;padding:14px;z-index:9}#m div{background:#fff;border-radius:14px;padding:16px;width:100%;max-width:420px}#m input,#m select,#m textarea{width:100%;margin:5px 0;font:inherit;padding:9px;border:1px solid #cdd8df;border-radius:8px}.col.ov{outline:2px dashed #0b3b5c;background:#dbe7ee}.vz{color:#8a99a5;font-size:12.5px;text-align:center;padding:14px 4px}.c{cursor:grab}.c.hot{border-left:4px solid #e11d48}.c small.nt{color:#41525f;margin-top:4px;word-break:normal}
.tag.v{background:#fff4e5;color:#b45309}.tag.t{background:#efe9ff;color:#4c2fa3}.tag.fatrasado{background:#fde8e8;color:#b00020}.tag.fhoje{background:#fff4e5;color:#b45309}.tag.ffuturo{background:#eef2f5}td.fatrasado{color:#b00020;font-weight:700}td.fhoje{color:#b45309;font-weight:700}
.fl{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;align-items:center}.fl input,.fl select,.fl button{font:inherit;padding:8px 10px;border:1px solid #cdd8df;border-radius:8px;background:#fff}.fl input{flex:1;min-width:180px}.fl button.on{background:#0b3b5c;color:#fff;border-color:#0b3b5c}#nres{color:#5b6b78;font-size:13px}#al a{display:block;background:#fff4e5;color:#b45309;padding:10px 14px;border-radius:10px;margin-bottom:12px;text-decoration:none;font-weight:700}
.tw{overflow-x:auto}.c select.mv{width:auto;margin:0;padding:5px;font-size:12px}.mb{max-height:92vh;overflow:auto}#md{position:fixed;inset:0;background:rgba(0,0,0,.45);display:none;align-items:center;justify-content:center;padding:14px;z-index:9}#md>div{background:#fff;border-radius:14px;padding:16px;width:100%;max-width:640px}
.mb h3{margin:0 0 10px}.mb h3 small{font-weight:400;color:#5b6b78;font-size:12px}.mb .g{display:grid;grid-template-columns:1fr 1fr;gap:10px}.mb label{font-size:12.5px;color:#41525f;display:block;margin-top:6px}.mb input,.mb select,.mb textarea{width:100%;margin-top:3px;font:inherit;padding:8px;border:1px solid #cdd8df;border-radius:8px}.mb .tg{margin:10px 0}.chip{cursor:pointer;opacity:.45;padding:4px 10px;font-size:12.5px}.chip.on{opacity:1;outline:2px solid #4c2fa3}.hs{max-height:130px;overflow:auto;font-size:13px;margin-top:6px}.hs div{padding:3px 0;border-bottom:1px solid #edf1f4}.mb .row a{display:inline-block}
@media(max-width:600px){.mb .g{grid-template-columns:1fr}}</style></head><body>'
    . '<header><h1>CRM · <span id="s"></span></h1><div><a href="/stats/" style="color:#cfe8fb;margin-right:10px">Resultados</a><select id="per"><option value="7">7 dias</option><option value="30" selected>30 dias</option><option value="90">90 dias</option><option value="0">Tudo</option></select> <button class="btn" id="add">+ Novo contato</button></div></header>'
    . '<main><div id="al"></div><div class="kp" id="kp"></div><div class="fl"><input id="fq" placeholder="Buscar por nome, telefone, tag, observação... (tecla /)"><select id="fo"></select><select id="ft"></select><select id="fp"><option value="">Toda prioridade</option><option value="alta">🔥 Alta</option><option value="normal">Normal</option><option value="baixa">Baixa</option></select><select id="fc"><option value="">Todos os canais</option><option value="whatsapp">WhatsApp</option><option value="telefone">Telefone</option><option value="formulario">Formulário</option><option value="manual">Manual</option></select><select id="fr"><option value="">Qualquer retorno</option><option value="pend">Retornos de hoje/atrasados</option><option value="atrasado">Atrasados</option><option value="hoje">Hoje</option><option value="futuro">Agendados</option><option value="sem">Sem retorno marcado</option></select><button id="vk" class="on">Quadro</button><button id="vl">Lista</button><button id="cv">Exportar CSV</button><button id="lp">Limpar</button><span id="nres"></span></div><div class="pipe" id="pipe"></div><div id="lst" style="display:none"></div><h2>Cliques ainda sem identificação</h2><div id="cl"></div><h2>Vendas por origem</h2><div id="po"></div><h2>Vendas por página de entrada</h2><div id="pp"></div><h2>Motivos de perda</h2><div id="pm"></div></main><div id="md"></div>'
    . ($cfg['ga'] ? '<script async src="https://www.googletagmanager.com/gtag/js?id=' . esc_attr($cfg['ga']) . '"></script><script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments)}gtag("js",new Date());gtag("config",' . wp_json_encode($cfg['ga']) . ',{send_page_view:false});</script>' : '<script>function gtag(){}</script>')
    . '<script>var C=' . $j . ';' . bap_crm_js() . '</script></body></html>';
}
function bap_crm_js() {
    return <<<'JS'
var E=[["novo","Novos"],["contatado","Contatados"],["orcamento","Orçamento enviado"],["agendado","Agendados"],["fechado","Fechados"],["perdido","Perdidos"]],EN={};E.forEach(function(e){EN[e[0]]=e[1]});
var L=[],HJ="",H={"X-WP-Nonce":C.nonce,"Content-Type":"application/json"},F={q:"",o:"",t:"",p:"",c:"",r:""},V="kanban",SO={k:"criado",d:-1},ABERTO=0;
var TAGS=["Urgente","Empresa","Residencial","Orçamento alto","Cliente recorrente","Indicação","Retornar"];
var OR={google:"Google orgânico",google_ads:"Google Ads",outras_buscas:"Bing/outras buscas",redes:"Redes sociais",direto:"Direto",outros_sites:"Outros sites",indicacao:"Indicação",manual:"Manual",outro:"Outro","":"Não identificada"};
var PR={alta:"🔥 Alta",normal:"Normal",baixa:"Baixa"};
var $=function(i){return document.getElementById(i)},R=function(v){return "R$ "+Number(v||0).toLocaleString("pt-BR",{minimumFractionDigits:2,maximumFractionDigits:2})};
function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function api(b,u){return fetch(u||C.api,{method:"POST",headers:H,body:JSON.stringify(b)}).then(function(r){return r.json()})}
function carregar(){return fetch(C.api,{headers:H}).then(function(r){return r.json()}).then(function(d){L=d.leads||[];HJ=(d.agora||"").slice(0,10);desenhar()})}
function path(u){try{return new URL(u).pathname}catch(e){return u||"-"}}
function tg(x){return String(x.tags||"").split(",").map(function(s){return s.trim()}).filter(Boolean)}
function achar(id){return L.filter(function(i){return i.id==id})[0]}
function dBR(d){return d?d.slice(8,10)+"/"+d.slice(5,7):""}
function fu(x){if(!x.proximo||x.etapa==="fechado"||x.etapa==="perdido")return"";return x.proximo<HJ?"atrasado":x.proximo===HJ?"hoje":"futuro"}
function filtra(base){var q=F.q.toLowerCase().trim(),dg=F.q.replace(/\D/g,"");return base.filter(function(x){
 if(F.o&&x.origem!==F.o)return false;if(F.c&&x.canal!==F.c)return false;if(F.p&&(x.prioridade||"normal")!==F.p)return false;
 if(F.t&&tg(x).map(function(s){return s.toLowerCase()}).indexOf(F.t.toLowerCase())<0)return false;
 if(F.r){var f=fu(x);if(F.r==="pend"?!(f==="hoje"||f==="atrasado"):F.r==="sem"?(x.proximo||x.etapa==="fechado"||x.etapa==="perdido"):f!==F.r)return false}
 if(q){var h=[x.nome,x.telefone,x.email,x.notas,x.servico,x.tags,x.pagina,x.motivo,OR[x.origem]].join(" ").toLowerCase();if(h.indexOf(q)<0&&!(dg.length>=3&&String(x.telefone||"").replace(/\D/g,"").indexOf(dg)>=0))return false}
 return true})}
function desenhar(){var d=+$("per").value,lim=d?Date.now()-d*864e5:0,v=L.filter(function(x){return !lim||new Date(x.criado.replace(" ","T")).getTime()>=lim});
 var cl=v.filter(function(x){return x.etapa==="clique"}),ldA=v.filter(function(x){return x.etapa!=="clique"}),ld=filtra(ldA),fe=ldA.filter(function(x){return x.etapa==="fechado"}),and=ldA.filter(function(x){return["contatado","orcamento","agendado"].indexOf(x.etapa)>=0});
 var rec=fe.reduce(function(a,x){return a+ +x.valor},0),org=fe.filter(function(x){return x.origem==="google"||x.origem==="outras_buscas"}),aberto=and.reduce(function(a,x){return a+ +x.valor},0);
 var hoje=L.filter(function(x){return fu(x)==="hoje"}).length,atr=L.filter(function(x){return fu(x)==="atrasado"}).length;
 $("al").innerHTML=(hoje||atr)?'<a href="#" onclick="F.r=\'pend\';$(\'fr\').value=\'pend\';desenhar();return false">⏰ '+(atr?atr+' retorno'+(atr>1?"s":"")+' atrasado'+(atr>1?"s":""):"")+(atr&&hoje?" e ":"")+(hoje?hoje+' para hoje':"")+' — clique para ver</a>':"";
 $("kp").innerHTML=[[cl.length+ldA.filter(function(x){return x.canal!=="manual"}).length,"Contatos pelo site"],[ldA.length,"Leads registrados"],[and.length+(aberto?" · "+R(aberto):""),"Em andamento"],[fe.length,"Vendas fechadas"],[R(rec),"Receita fechada"],[org.length+" · "+R(org.reduce(function(a,x){return a+ +x.valor},0)),"Vendas da busca orgânica"],
  [(cl.length+ldA.length?Math.round(fe.length/(cl.length+ldA.length)*1000)/10:0)+"%","Contato → venda"],[fe.length?R(rec/fe.length):"—","Ticket médio"]].map(function(k){return'<div class="k"><b>'+esc(k[0])+'</b><span>'+k[1]+'</span></div>'}).join("");
 var us=L.filter(function(x){return x.etapa!=="clique"});var ot={};us.forEach(function(x){if(x.origem)ot[x.origem]=1});var tt={};TAGS.forEach(function(t){tt[t]=1});us.forEach(function(x){tg(x).forEach(function(t){tt[t]=1})});
 fill("fo",ot,function(k){return OR[k]||k},"Todas as origens",F.o);fill("ft",tt,function(k){return k},"Todas as tags",F.t);
 $("nres").textContent=ld.length+" de "+ldA.length+" contato"+(ldA.length===1?"":"s");
 $("vk").className=V==="kanban"?"on":"";$("vl").className=V==="lista"?"on":"";
 if(V==="kanban"){$("pipe").style.display="";$("lst").style.display="none";
  $("pipe").innerHTML=E.map(function(e){var it=ld.filter(function(x){return x.etapa===e[0]});it.sort(function(a,b){return(b.prioridade==="alta")-(a.prioridade==="alta")||String(b.atualizado).localeCompare(String(a.atualizado))});
   return'<div class="col" data-e="'+e[0]+'" ondragover="event.preventDefault();this.classList.add(\'ov\')" ondragleave="this.classList.remove(\'ov\')" ondrop="soltar(event,\''+e[0]+'\');this.classList.remove(\'ov\')"><h3><span>'+e[1]+'</span><span>'+it.length+(+it.reduce(function(a,x){return a+ +x.valor},0)?" · "+R(it.reduce(function(a,x){return a+ +x.valor},0)):"")+'</span></h3>'+it.map(card).join("")+(it.length?"":'<div class="vz">Arraste um contato para cá</div>')+'</div>'}).join("")}
 else{$("pipe").style.display="none";$("lst").style.display="";lista(ld)}
 $("cl").innerHTML=cl.length?'<table><tr><th>Quando</th><th>Canal</th><th>Origem</th><th>Página</th><th></th></tr>'+cl.slice(0,40).map(function(x){return'<tr><td>'+esc(x.criado.slice(5,16))+'</td><td>'+esc(x.canal)+(x.local?" ("+esc(x.local)+")":"")+'</td><td>'+esc(OR[x.origem]||x.origem)+'</td><td>'+esc(path(x.pagina))+'</td><td><button onclick="ident('+x.id+')">Identificar</button> <button onclick="apagar('+x.id+')">×</button></td></tr>'}).join("")+'</table>':'<div class="k">Nenhum clique no período.</div>';
 function agrup(ch,arr){var m={};arr.forEach(function(x){var k=ch(x);m[k]=m[k]||{n:0,v:0};m[k].n++;m[k].v+=+x.valor});var a=Object.keys(m).sort(function(p,q){return m[q].v-m[p].v||m[q].n-m[p].n});return a.length?'<table><tr><th></th><th>Qtde</th><th>Receita</th></tr>'+a.map(function(k){return'<tr><td>'+esc(k)+'</td><td>'+m[k].n+'</td><td>'+R(m[k].v)+'</td></tr>'}).join("")+'</table>':'<div class="k">Ainda sem registros no período.</div>'}
 $("po").innerHTML=agrup(function(x){return OR[x.origem]||x.origem||"Não identificada"},fe);$("pp").innerHTML=agrup(function(x){return x.pagina_entrada||path(x.pagina)},fe);
 $("pm").innerHTML=agrup(function(x){return x.motivo||"Sem motivo informado"},ldA.filter(function(x){return x.etapa==="perdido"}))}
function fill(id,o,lb,tx,sel){var e=$(id),h='<option value="">'+tx+'</option>';Object.keys(o).sort().forEach(function(k){h+='<option value="'+esc(k)+'"'+(k===sel?" selected":"")+'>'+esc(lb(k))+'</option>'});if(e.innerHTML!==h)e.innerHTML=h}
function card(x){var tel=(x.telefone||"").replace(/\D/g,""),f=fu(x),h='<div class="c'+(x.prioridade==="alta"?" hot":"")+'" draggable="true" ondragstart="event.dataTransfer.setData(\'text/plain\','+x.id+')" ondblclick="abrir('+x.id+')"><b onclick="abrir('+x.id+')" style="cursor:pointer">'+(x.prioridade==="alta"?"🔥 ":"")+esc(x.nome||"(sem nome)")+'</b>';
 if(x.telefone)h+='<small>'+esc(x.telefone)+'</small>';if(x.servico)h+='<small>'+esc(x.servico)+'</small>';
 h+='<span class="tag org">'+esc(OR[x.origem]||x.origem||"—")+'</span><span class="tag">'+esc(x.canal)+'</span>';if(+x.valor)h+='<span class="tag v">'+R(x.valor)+'</span>';tg(x).forEach(function(t){h+='<span class="tag t">'+esc(t)+'</span>'});
 if(f)h+='<span class="tag f'+f+'">'+(f==="atrasado"?"⏰ atrasado ":f==="hoje"?"⏰ hoje ":"📅 ")+dBR(x.proximo)+'</span>';
 if(x.notas)h+='<small class="nt">'+esc(x.notas.slice(0,90))+(x.notas.length>90?"…":"")+'</small>';
 h+='<div class="row">'+(tel?'<a class="wa" target="_blank" href="https://wa.me/'+(tel.length<=11?"55"+tel:tel)+'">WhatsApp</a><a href="tel:'+tel+'">Ligar</a>':"")+'<button onclick="abrir('+x.id+')">Abrir</button><select class="mv" onchange="mover('+x.id+',this.value)" title="Mover para">'+E.map(function(e){return'<option value="'+e[0]+'"'+(e[0]===x.etapa?" selected":"")+'>'+(e[0]===x.etapa?"Etapa: ":"→ ")+e[1]+'</option>'}).join("")+'</select></div></div>';return h}
function lista(ld){var k=SO.k,dr=SO.d;ld=ld.slice().sort(function(a,b){var p=a[k]||"",q=b[k]||"";if(k==="valor"){p=+p;q=+q}return(p>q?1:p<q?-1:0)*dr});
 var th=function(k,t){return'<th onclick="ordem(\''+k+'\')" style="cursor:pointer">'+t+(SO.k===k?(SO.d>0?" ▲":" ▼"):"")+'</th>'};
 $("lst").innerHTML=ld.length?'<div class="tw"><table><tr>'+th("criado","Entrada")+th("nome","Nome")+'<th>Telefone</th>'+th("etapa","Etapa")+th("origem","Origem")+'<th>Tags</th>'+th("valor","Valor")+th("proximo","Retorno")+'<th></th></tr>'+ld.map(function(x){var f=fu(x),tel=(x.telefone||"").replace(/\D/g,"");return'<tr><td>'+esc((x.criado||"").slice(5,16))+'</td><td><a href="#" onclick="abrir('+x.id+');return false">'+(x.prioridade==="alta"?"🔥 ":"")+esc(x.nome||"(sem nome)")+'</a></td><td>'+esc(x.telefone)+'</td><td><select onchange="mover('+x.id+',this.value)">'+E.map(function(e){return'<option value="'+e[0]+'"'+(e[0]===x.etapa?" selected":"")+'>'+e[1]+'</option>'}).join("")+'</select></td><td>'+esc(OR[x.origem]||x.origem||"—")+'</td><td>'+tg(x).map(function(t){return'<span class="tag t">'+esc(t)+'</span>'}).join("")+'</td><td>'+(+x.valor?R(x.valor):"")+'</td><td class="f'+f+'">'+(x.proximo?dBR(x.proximo):"")+'</td><td>'+(tel?'<a target="_blank" href="https://wa.me/'+(tel.length<=11?"55"+tel:tel)+'">WhatsApp</a>':"")+'</td></tr>'}).join("")+'</table></div>':'<div class="k">Nenhum contato com esses filtros.</div>'}
function ordem(k){SO=SO.k===k?{k:k,d:-SO.d}:{k:k,d:k==="nome"||k==="proximo"||k==="etapa"||k==="origem"?1:-1};desenhar()}
function soltar(ev,e){ev.preventDefault();var id=ev.dataTransfer.getData("text/plain");if(id)mover(+id,e)}
function mover(id,e){var x=achar(id);if(!x||x.etapa===e){desenhar();return}
 if(e==="fechado"||e==="perdido"){abrir(id,e);return}
 api({id:id,etapa:e}).then(carregar)}
function opts(a,s){return a.map(function(o){return'<option value="'+esc(o[0])+'"'+(o[0]===s?" selected":"")+'>'+esc(o[1])+'</option>'}).join("")}
function abrir(id,e){var x=id?achar(id):{id:0,etapa:e||"novo",origem:"manual",canal:"manual",prioridade:"normal",valor:0,nome:"",telefone:"",email:"",servico:"",notas:"",tags:"",proximo:"",motivo:""};ABERTO=id;var et=e||x.etapa;
 var sel=tg(x),mt=TAGS.slice();sel.forEach(function(t){if(mt.indexOf(t)<0)mt.push(t)});
 $("md").innerHTML='<div class="mb"><h3>'+(id?"Contato":"Novo contato")+(id?' <small>#'+id+' · entrou em '+esc((x.criado||"").slice(0,16))+'</small>':"")+'</h3><div class="g">'
 +'<label>Nome<input id="dn" value="'+esc(x.nome)+'"></label><label>Telefone / WhatsApp<input id="dt" inputmode="tel" value="'+esc(x.telefone)+'"></label>'
 +'<label>E-mail<input id="de" value="'+esc(x.email)+'"></label><label>Serviço / interesse<input id="ds" value="'+esc(x.servico)+'" placeholder="ex.: caça-vazamento"></label>'
 +'<label>Etapa<select id="dE">'+opts(E,et)+'</select></label><label>Prioridade<select id="dp">'+opts([["alta",PR.alta],["normal",PR.normal],["baixa",PR.baixa]],x.prioridade||"normal")+'</select></label>'
 +'<label>Origem<select id="do">'+opts([["google","Google (orgânico)"],["google_ads","Google Ads"],["outras_buscas","Bing / outras buscas"],["redes","Redes sociais"],["direto","Direto"],["indicacao","Indicação"],["manual","Manual"],["outro","Outro"]],x.origem)+'</select></label><label>Valor (R$)<input id="dv" inputmode="decimal" value="'+(+x.valor||"")+'"></label>'
 +'<label>Próximo contato<input id="dr" type="date" value="'+esc(x.proximo||"")+'"></label><label id="lm" style="display:none">Motivo da perda<select id="dm">'+opts([["","Selecione"],["Preço","Preço"],["Fechou com outro","Fechou com outro"],["Sem resposta","Sem resposta"],["Fora da região","Fora da região"],["Só pesquisando","Só pesquisando"],["Resolveu sozinho","Resolveu sozinho"],["Outro","Outro"]],x.motivo||"")+'</select></label></div>'
 +'<div class="tg"><b>Tags</b><div id="dg">'+mt.map(function(t){return'<span class="tag t chip'+(sel.indexOf(t)>=0?" on":"")+'" onclick="this.classList.toggle(\'on\')">'+esc(t)+'</span>'}).join("")+'</div><div class="row"><input id="dn2" placeholder="Nova tag" style="flex:1"><button onclick="novaTag()">+ Adicionar</button></div></div>'
 +'<label>Observações<textarea id="dx" rows="3">'+esc(x.notas)+'</textarea></label>'
 +(id?'<div class="tg"><b>Histórico</b><div class="row"><input id="dh" placeholder="Registrar ligação, conversa, orçamento..." style="flex:1"><button onclick="addLog()">Registrar</button></div><div id="hs" class="hs">Carregando...</div></div>':"")
 +'<div class="row"><button class="btn" onclick="salvar()">Salvar</button><button onclick="fechar()">Cancelar</button>'+(id&&x.telefone?'<a class="wa" target="_blank" href="https://wa.me/'+(function(t){return t.length<=11?"55"+t:t})(x.telefone.replace(/\D/g,""))+'">WhatsApp</a><a href="tel:'+esc(x.telefone.replace(/\D/g,""))+'">Ligar</a>':"")+(id?'<button style="margin-left:auto;color:#b00020" onclick="apagar('+id+')">Apagar</button>':"")+'</div></div>';
 $("md").style.display="flex";$("dE").onchange=mostraMotivo;mostraMotivo();if(id)hist();
 if(!id)$("dt").onblur=function(){var d=this.value.replace(/\D/g,"");if(d.length>=8){var du=L.filter(function(i){return String(i.telefone||"").replace(/\D/g,"").slice(-8)===d.slice(-8)})[0];if(du&&!$("dup")){this.insertAdjacentHTML("afterend",'<small id="dup" style="color:#b45309">Já existe: '+esc(du.nome||"(sem nome)")+' ('+EN[du.etapa]+') — <a href="#" onclick="abrir('+du.id+');return false">abrir</a></small>')}}}}
function mostraMotivo(){$("lm").style.display=$("dE").value==="perdido"?"":"none"}
function novaTag(){var v=$("dn2").value.replace(/,/g," ").trim();if(!v)return;$("dg").insertAdjacentHTML("beforeend",'<span class="tag t chip on" onclick="this.classList.toggle(\'on\')">'+esc(v)+'</span>');$("dn2").value=""}
function fechar(){$("md").style.display="none";ABERTO=0}
function salvar(){var et=$("dE").value,v=parseFloat(String($("dv").value||"0").replace(/\./g,"").replace(",","."))||0;if(et==="fechado"&&!v&&!confirm("Venda sem valor. Salvar assim mesmo?"))return;if(et==="perdido"&&!$("dm").value&&!confirm("Sem motivo da perda. Salvar assim mesmo?"))return;
 var tags=[].slice.call(document.querySelectorAll("#dg .chip.on")).map(function(e){return e.textContent}).join(",");
 var b={id:ABERTO,nome:$("dn").value,telefone:$("dt").value,email:$("de").value,servico:$("ds").value,etapa:et,prioridade:$("dp").value,origem:$("do").value,valor:v,proximo:$("dr").value,motivo:et==="perdido"?$("dm").value:"",tags:tags,notas:$("dx").value};
 if(!ABERTO){b.canal="manual";b.origem_txt=b.origem}
 if(et==="fechado"&&!C.mp)try{gtag("event","venda_fechada",{value:v,currency:"BRL",origem:b.origem||""})}catch(er){}
 api(b).then(function(){fechar();carregar()})}
function hist(){fetch(C.log+"?id="+ABERTO,{headers:H}).then(function(r){return r.json()}).then(function(d){var a=d.log||[];$("hs").innerHTML=a.length?a.map(function(l){return'<div><small>'+esc(l.criado.slice(5,16))+'</small> '+(l.tipo==="nota"?"📝 ":l.tipo==="etapa"?"➡️ ":"")+esc(l.texto)+'</div>'}).join(""):"Sem registros ainda."})}
function addLog(){var t=$("dh").value.trim();if(!t)return;api({id:ABERTO,nota_nova:t}).then(function(){$("dh").value="";hist()})}
function ident(id){abrir(id,"contatado")}
function apagar(id){if(confirm("Apagar este registro?"))api({id:id},C.del).then(function(){fechar();carregar()})}
function csv(){var d=filtra(L.filter(function(x){return x.etapa!=="clique"})),q=function(s){return'"'+String(s==null?"":s).replace(/"/g,'""')+'"'},h=["Entrada","Nome","Telefone","E-mail","Serviço","Etapa","Prioridade","Origem","Tags","Valor","Próximo contato","Motivo da perda","Observações"];
 var l=[h.map(q).join(";")].concat(d.map(function(x){return[x.criado,x.nome,x.telefone,x.email,x.servico,EN[x.etapa],x.prioridade,OR[x.origem]||x.origem,x.tags,x.valor,x.proximo,x.motivo,x.notas].map(q).join(";")}));
 var a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["﻿"+l.join("\n")],{type:"text/csv;charset=utf-8"}));a.download="contatos-"+HJ+".csv";a.click()}
function limpar(){F={q:"",o:"",t:"",p:"",c:"",r:""};["fq","fo","ft","fp","fc","fr"].forEach(function(i){$(i).value=""});desenhar()}
$("s").textContent=C.site;$("per").onchange=desenhar;$("add").onclick=function(){abrir(0)};
$("fq").oninput=function(){F.q=this.value;desenhar()};[["fo","o"],["ft","t"],["fp","p"],["fc","c"],["fr","r"]].forEach(function(p){$(p[0]).onchange=function(){F[p[1]]=this.value;desenhar()}});
$("vk").onclick=function(){V="kanban";desenhar()};$("vl").onclick=function(){V="lista";desenhar()};$("cv").onclick=csv;$("lp").onclick=limpar;
document.addEventListener("keydown",function(e){if(e.key==="Escape")fechar();if(e.key==="/"&&document.activeElement.tagName!=="INPUT"&&document.activeElement.tagName!=="TEXTAREA"){e.preventDefault();$("fq").focus()}});
carregar();
JS;
}

// ---------------------------------------------------------------------------------------------
// 15. /stats: painel de resultados para o cliente (visitas, cliques, contatos, vendas, palavras-chave, simulador)
// ---------------------------------------------------------------------------------------------
function bap_stats_pagina($cfg) {
    $css = <<<'CSS'
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:#f1f5f8;color:#14212b}a{color:inherit}
.top{background:linear-gradient(135deg,#0b3b5c,#0f5e8c);color:#fff;padding:22px 18px}.top .in{max-width:1200px;margin:0 auto;display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap}
.top h1{margin:0;font-size:24px}.top p{margin:4px 0 0;color:#cfe8fb}.ctl select,.ctl button{font:inherit;border:0;border-radius:9px;padding:9px 13px;margin-left:6px;cursor:pointer}.ctl button{background:#25d366;color:#fff;font-weight:800}
main{max-width:1200px;margin:0 auto;padding:16px}.kp{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}.k{background:#fff;border-radius:14px;padding:15px;box-shadow:0 1px 3px rgba(0,0,0,.07)}
.k b{display:block;font-size:27px;line-height:1.1;color:#0b3b5c}.k span{color:#5b6b78;font-size:13px}.k.g b{color:#128c4a}.k.o b{color:#d97706}
.g2{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px;margin-top:14px}.card{background:#fff;border-radius:14px;padding:16px;box-shadow:0 1px 3px rgba(0,0,0,.07)}
.card h2{margin:0 0 4px;font-size:16px}.card p.s{margin:0 0 10px;color:#5b6b78;font-size:13px}table{width:100%;border-collapse:collapse;font-size:13.5px}td,th{padding:7px 6px;border-bottom:1px solid #eef2f5;text-align:left}th{color:#5b6b78;font-weight:600;font-size:12px}td.n,th.n{text-align:right}
.bar{height:9px;border-radius:5px;background:#e3edf3;overflow:hidden}.bar i{display:block;height:100%;background:linear-gradient(90deg,#0f5e8c,#25d366)}.fn{display:flex;align-items:center;gap:10px;margin:8px 0;font-size:14px}.fn .l{width:130px;flex:none}.fn .bar{flex:1;height:22px;border-radius:7px}.fn .v{width:60px;text-align:right;font-weight:700}
.sim label{display:block;margin:10px 0 2px;font-size:13px;color:#41525f}.sim input[type=range]{width:100%}.sim .out{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin-top:12px}.sim .out div{background:#f1f7fb;border-radius:10px;padding:10px}.sim .out b{display:block;font-size:20px;color:#0b3b5c}
svg text{font:11px system-ui;fill:#5b6b78}.roi h2{font-size:18px}.roi .rg{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;margin-top:10px}.roi .bx{border-radius:12px;padding:14px;background:#f1f7fb}.roi .bx.v{background:#e8f8ee}.roi .bx.p{background:#fff4e5}
.roi .bx h3{margin:0 0 6px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:#41525f}.roi .bx b{display:block;font-size:26px;color:#0b3b5c}.roi .bx.v b{color:#128c4a}.roi .bx.p b{color:#b45309}.roi .bx small{display:block;color:#5b6b78;margin-top:4px}
.aj{margin-top:12px;background:#f1f7fb;border-radius:12px;padding:10px 14px}.aj summary{cursor:pointer;font-weight:700;color:#0b3b5c}.ajg{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:10px 0;align-items:end}.ajg label{font-size:13px;color:#41525f;display:block}.ajg input{display:block;width:100%;margin-top:4px;padding:8px;border:1px solid #c9d6df;border-radius:8px;font:inherit}.ajg button{padding:10px;border:0;border-radius:8px;background:#0b3b5c;color:#fff;font-weight:700;cursor:pointer}.aj small{color:#5b6b78}.roi .eco{margin-top:12px;padding:12px 14px;border-radius:12px;background:#0b3b5c;color:#fff;font-size:15px}.roi .eco b{color:#7dffb0}.roi label{font-size:13px;color:#41525f}.roi input[type=range]{width:100%}.foot{text-align:center;color:#7b8b98;font-size:12.5px;margin:22px 0}.pill{display:inline-block;background:#e3f8e9;color:#146c34;border-radius:6px;padding:1px 7px;font-size:12px}
@media print{.ctl{display:none}body{background:#fff}.card,.k{box-shadow:none;border:1px solid #e3e8ec}}
CSS;
    $js = <<<'JS'
var $=function(i){return document.getElementById(i)},R=function(v){return "R$ "+Number(v||0).toLocaleString("pt-BR",{minimumFractionDigits:2,maximumFractionDigits:2})},N=function(v){return Number(v||0).toLocaleString("pt-BR")};
function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
var OR={google:"Google (busca orgânica)",google_ads:"Google Ads",outras_buscas:"Bing e outras buscas",redes:"Redes sociais",direto:"Acesso direto",outros_sites:"Outros sites",indicacao:"Indicação",manual:"Registro manual",outro:"Outros","":"Não identificada"};
var D=null;
function path(u){try{return new URL(u,"http://x").pathname}catch(e){return u||"/"}}
function dia(s){return String(s).slice(0,10)}
function ds(n){var o=[],t=new Date();for(var i=n-1;i>=0;i--){var d=new Date(t.getTime()-i*864e5);o.push(d.toISOString().slice(0,10))}return o}
function linha(vals,labs,cor){var W=520,H=170,p=26,m=Math.max.apply(null,vals.concat([1])),x=function(i){return p+i*(W-2*p)/Math.max(vals.length-1,1)},y=function(v){return H-22-(v/m)*(H-40)};
 var pts=vals.map(function(v,i){return x(i)+","+y(v)}).join(" "),a=p+","+(H-22)+" "+pts+" "+x(vals.length-1)+","+(H-22);
 var g="";for(var k=0;k<=3;k++){var yy=H-22-k*(H-40)/3;g+='<line x1="'+p+'" x2="'+(W-p)+'" y1="'+yy+'" y2="'+yy+'" stroke="#eef2f5"/><text x="2" y="'+(yy+4)+'">'+Math.round(m*k/3)+'</text>'}
 return'<svg viewBox="0 0 '+W+' '+H+'" width="100%">'+g+'<polygon points="'+a+'" fill="'+cor+'" opacity=".12"/><polyline points="'+pts+'" fill="none" stroke="'+cor+'" stroke-width="2.4" stroke-linejoin="round"/><text x="'+p+'" y="'+(H-6)+'">'+labs[0].slice(5)+'</text><text x="'+(W-p-28)+'" y="'+(H-6)+'">'+labs[labs.length-1].slice(5)+'</text></svg>'}
function barras(vals,labs,cor){var W=520,H=170,p=26,m=Math.max.apply(null,vals.concat([1])),bw=(W-2*p)/vals.length;
 var b=vals.map(function(v,i){var h=(v/m)*(H-40);return'<rect x="'+(p+i*bw+1)+'" y="'+(H-22-h)+'" width="'+Math.max(bw-2,1)+'" height="'+h+'" rx="2" fill="'+cor+'"/>'}).join("");
 return'<svg viewBox="0 0 '+W+' '+H+'" width="100%"><text x="2" y="14">'+m+'</text>'+b+'<text x="'+p+'" y="'+(H-6)+'">'+labs[0].slice(5)+'</text><text x="'+(W-p-28)+'" y="'+(H-6)+'">'+labs[labs.length-1].slice(5)+'</text></svg>'}
function tab(cab,rows){return'<table><tr>'+cab.map(function(c,i){return'<th'+(i?' class="n"':'')+'>'+c+'</th>'}).join("")+'</tr>'+(rows.length?rows.map(function(r){return'<tr>'+r.map(function(c,i){return'<td'+(i?' class="n"':'')+'>'+c+'</td>'}).join("")+'</tr>'}).join(""):'<tr><td colspan="'+cab.length+'" style="color:#7b8b98">Ainda sem dados neste período.</td></tr>')+'</table>'}
function agr(arr,fn){var m={};arr.forEach(function(x){var k=fn(x);m[k]=(m[k]||0)+1});return Object.keys(m).map(function(k){return[k,m[k]]}).sort(function(a,b){return b[1]-a[1]})}
function carregar(){fetch(C.dados,{headers:{"X-WP-Nonce":C.nonce}}).then(function(r){return r.json()}).then(function(d){D=d;$("emp").textContent=d.cfg.empresa;$("sub").textContent=(d.cfg.servico?d.cfg.servico.charAt(0).toUpperCase()+d.cfg.servico.slice(1)+(d.cfg.cidade?" em "+d.cfg.cidade:""):"")+" · resultados do site";desenhar()})}
function desenhar(){var n=+$("per").value,dias=ds(n),lim=dias[0],V=(D.visitas&&D.visitas.dias)||{},L=D.leads||[],S=D.snap||{};
 var lp=L.filter(function(x){return dia(x.criado)>=lim}),cont=lp.filter(function(x){return x.canal==="whatsapp"||x.canal==="telefone"||x.canal==="formulario"}),wa=lp.filter(function(x){return x.canal==="whatsapp"}).length,tl=lp.filter(function(x){return x.canal==="telefone"}).length,fo=lp.filter(function(x){return x.canal==="formulario"}).length;
 var leads=lp.filter(function(x){return x.etapa!=="clique"}),fe=lp.filter(function(x){return x.etapa==="fechado"}),orc=lp.filter(function(x){return x.etapa==="orcamento"||x.etapa==="agendado"||x.etapa==="fechado"}),cto=lp.filter(function(x){return ["contatado","orcamento","agendado","fechado"].indexOf(x.etapa)>=0}),rec=fe.reduce(function(a,x){return a+ +x.valor},0);
 var vis=dias.reduce(function(a,d){return a+(+V[d]||0)},0),mens=+(D.cfg.mensalidade||0)*n/30,ret=mens?rec/mens:0,tx=vis?cont.length/vis*100:0;
 $("kp").innerHTML=[["",N(vis),"Visitas no site"],["g",N(wa),"Cliques no WhatsApp"],["g",N(tl),"Cliques no telefone"],["",N(fo),"Pedidos de orçamento (formulário)"],["g",N(cont.length),"Contatos recebidos"],["",tx.toFixed(1).replace(".",",")+"%","Visitas que viraram contato"],["o",N(fe.length),"Vendas fechadas"],["o",R(rec),"Receita das vendas"]].concat(mens?[["o",ret.toFixed(1).replace(".",",")+"x","Retorno sobre o investimento"]]:[]).map(function(k){return'<div class="k '+k[0]+'"><b>'+k[1]+'</b><span>'+k[2]+'</span></div>'}).join("");
 var cd=dias.map(function(d){return cont.filter(function(x){return dia(x.criado)===d}).length});
 $("g1").innerHTML=linha(dias.map(function(d){return +V[d]||0}),dias,"#0f5e8c");$("g2").innerHTML=barras(cd,dias,"#25d366");
 var f=[["Visitas",vis],["Contatos (WhatsApp, telefone, formulário)",cont.length],["Atendidos",cto.length],["Orçamento enviado",orc.length],["Venda fechada",fe.length]],mx=Math.max(f[0][1],1);
 $("fn").innerHTML=f.map(function(x){return'<div class="fn"><div class="l">'+x[0]+'</div><div class="bar"><i style="width:'+Math.max(x[1]/mx*100,x[1]?2:0)+'%"></i></div><div class="v">'+N(x[1])+'</div></div>'}).join("");
 var ga=S.ga||{},canais=ga.canais||{},ct=Object.keys(canais).map(function(k){return[k,canais[k]]}).sort(function(a,b){return b[1]-a[1]}),tt=ct.reduce(function(a,x){return a+x[1]},0)||1;
 $("or").innerHTML=ct.length?ct.map(function(x){return'<div class="fn"><div class="l" style="width:170px">'+esc(({"Organic Search":"Busca orgânica (Google/Bing)","Direct":"Acesso direto","Paid Search":"Anúncios pagos","Organic Social":"Redes sociais","Referral":"Outros sites","Unassigned":"Não identificado"})[x[0]]||x[0])+'</div><div class="bar"><i style="width:'+(x[1]/tt*100)+'%"></i></div><div class="v">'+Math.round(x[1]/tt*100)+'%</div></div>'}).join("")+'<p class="s">Fonte: Google Analytics, últimos '+(ga.periodo_dias||28)+' dias.</p>':
  (function(){var o=agr(lp,function(x){return OR[x.origem]||x.origem||"Não identificada"});return o.length?o.map(function(x){return'<div class="fn"><div class="l" style="width:170px">'+esc(x[0])+'</div><div class="bar"><i style="width:'+(x[1]/lp.length*100)+'%"></i></div><div class="v">'+x[1]+'</div></div>'}).join(""):"<p class=s>Aguardando os primeiros contatos.</p>"})();
 var g=S.gsc||{},q=(g.queries||[]).slice(0,12);
 $("kw").innerHTML=tab(["Palavra pesquisada no Google","Cliques","Aparições","Posição"],q.map(function(x){return[esc(x.query),N(x.cliques),N(x.impressoes),String(x.posicao).replace(".",",")]}))+'<p class="s" style="margin-top:8px">Fonte: Google Search Console, últimos 90 dias.</p>';
 var pq={};(g.pagina_query||[]).forEach(function(x){var p=path(x.page);(pq[p]=pq[p]||[]).push(x)});
 var pg=agr(lp.filter(function(x){return x.pagina||x.pagina_entrada}),function(x){return x.pagina_entrada||path(x.pagina)}).slice(0,8),vp={};fe.forEach(function(x){var k=x.pagina_entrada||path(x.pagina);vp[k]=(vp[k]||0)+ +x.valor});
 $("cl").innerHTML=tab(["Página que gerou contato","Contatos","Vendas (R$)","Palavras que levam a ela"],pg.map(function(x){var ws=(pq[x[0]]||[]).sort(function(a,b){return b.cliques-a.cliques}).slice(0,3).map(function(w){return esc(w.query)}).join(", ");return[esc(x[0]),x[1],vp[x[0]]?R(vp[x[0]]):"—",'<span style="font-size:12.5px;color:#41525f">'+(ws||"—")+'</span>']}));
 var po=agr(fe,function(x){return OR[x.origem]||x.origem||"Não identificada"}),vo={};fe.forEach(function(x){var k=OR[x.origem]||x.origem||"Não identificada";vo[k]=(vo[k]||0)+ +x.valor});
 $("vd").innerHTML=tab(["Origem das vendas","Vendas","Receita"],po.map(function(x){return[esc(x[0]),x[1],R(vo[x[0]])]}));
 var tk=fe.length?rec/fe.length:(+D.cfg.ticket||250),tc=cont.length&&vis?cont.length/vis:0.03,tf=cto.length?fe.length/Math.max(cto.length,1):0.3;
 $("sv").value=Math.round(n===30?vis:vis/n*30)||300;$("sc").value=(tc*100).toFixed(1);$("sf").value=Math.round(tf*100)||30;$("st").value=Math.round(tk);sim();
roi(n,lim,vis,cont.length,fe.length,rec);
 $("fim").textContent="Atualizado em "+D.agora.replace(" "," às ")+" · dados do próprio site, Google Analytics e Google Search Console";}
function roi(n,lim,vis,nc,nv,rec){var S=D.snap||{},g=(S.gsc&&S.gsc.dia)||[],mens=+(D.cfg.mensalidade||0);var aj='<details class="aj"'+(mens?'':' open')+'><summary>Ajustar valores</summary><div class="ajg"><label>Aluguel do site por mês (R$)<input id="ajm" type="number" min="0" step="10" value="'+mens+'"></label><label>Custo por clique no Google Ads (R$)<input id="ajc" type="number" min="0" step="0.1" value="'+(window._cpc||+(D.cfg.cpc||S.cpc||5))+'"></label><label>Valor médio de uma venda (R$)<input id="ajt" type="number" min="0" step="10" value="'+(+D.cfg.ticket||"")+'"></label><button id="ajs">Salvar</button><span id="ajo"></span></div><small>Visitas, contatos e vendas vêm automaticamente do Google Analytics e do CRM e não podem ser editados.</small></details>';
 if(!mens){$("roi").innerHTML='<h2>Seu investimento e o retorno</h2><p class="s">Informe o valor do aluguel para ver o retorno e a comparação com anúncios.</p>'+aj;bindAj(n,lim,vis,nc,nv,rec);return}
 var cm=g.filter(function(x){return String(x.date)>=lim}).reduce(function(a,x){return a+x.cliques},0),cl=cm||vis,cp=window._cpc||+(D.cfg.cpc||S.cpc||5),m=mens*n/30,pago=cl*cp,ganho=rec-m,roiP=m?ganho/m*100:0,eco=pago-m;
 $("roi").innerHTML='<h2>Seu investimento e o retorno</h2><p class="s">Quanto você paga pelo site, o que ele trouxe e quanto custaria conseguir o mesmo com anúncios.</p><div class="rg">'
 +'<div class="bx"><h3>Você investiu</h3><b>'+R(m)+'</b><small>aluguel do site ('+R(mens)+' por mês)</small></div>'
 +'<div class="bx v"><h3>Vendas registradas</h3><b>'+R(rec)+'</b><small>'+nv+' venda'+(nv===1?"":"s")+' · '+nc+' contato'+(nc===1?"":"s")+' recebido'+(nc===1?"":"s")+'</small></div>'
 +'<div class="bx v"><h3>Resultado após o aluguel</h3><b>'+(ganho>=0?"+":"")+R(ganho)+'</b><small>'+(nv?"Cada R$ 1 investido trouxe R$ "+(rec/m).toFixed(2).replace(".",","):"Ainda sem vendas registradas neste período")+'</small></div>'
 +'<div class="bx"><h3>Custo por contato</h3><b>'+(nc?R(m/nc):"—")+'</b><small>'+(nv?"Custo por venda: "+R(m/nv):"")+'</small></div></div>'
 +'<div class="rg"><div class="bx p"><h3>Para ter as mesmas visitas com anúncios</h3><b>'+R(pago)+'</b><small>'+N(cl)+' visitas vindas do Google × R$ '+cp.toFixed(2).replace(".",",")+' por clique (estimativa)</small></div>'
 +'<div class="bx p"><h3>Custo por contato / venda em anúncios</h3><b>'+(nc?R(pago/nc):"—")+'</b><small>'+(nv?"Por venda: "+R(pago/nv):"")+'</small></div>'
 +'<div class="bx"><label>Custo por clique no Google Ads (R$): <b style="display:inline;font-size:15px" id="cpv">'+cp.toFixed(2).replace(".",",")+'</b></label><input id="cps" type="range" min="1" max="20" step="0.5" value="'+cp+'"><small>Ajuste para o valor que você paga ou pagaria.</small></div></div>'
 +(eco>0?'<div class="eco">Com o aluguel você <b>economizou cerca de '+R(eco)+'</b> neste período em comparação com anúncios, e as visitas continuam chegando sem pagar por clique.</div>':'<div class="eco">Os anúncios para o mesmo volume de visitas custariam cerca de '+R(pago)+', e o site continua trazendo visitas sem pagar por clique.</div>');
 $("roi").insertAdjacentHTML("beforeend",aj);$("cps").oninput=function(){window._cpc=+this.value;roi(n,lim,vis,nc,nv,rec)};bindAj(n,lim,vis,nc,nv,rec)}
function bindAj(n,lim,vis,nc,nv,rec){$("ajs").onclick=function(){var b={mensalidade:+$("ajm").value||0,cpc:+$("ajc").value||0,ticket:+$("ajt").value||0};$("ajo").textContent="Salvando...";fetch(C.salvar,{method:"POST",headers:{"X-WP-Nonce":C.nonce,"Content-Type":"application/json"},body:JSON.stringify(b)}).then(function(r){return r.json()}).then(function(r){if(r&&r.ok){D.cfg=Object.assign(D.cfg,r.cfg);window._cpc=null;desenhar()}else $("ajo").textContent="Não foi possível salvar."}).catch(function(){$("ajo").textContent="Não foi possível salvar."})}}
function sim(){if(D.cfg.ticket&&!window._tk){window._tk=1;$("st").value=D.cfg.ticket}var v=+$("sv").value,c=+$("sc").value/100,f=+$("sf").value/100,t=+$("st").value,ct=v*c,vd=ct*f,rc=vd*t,m=+(D.cfg.mensalidade||0);
 $("lv").textContent=N(v);$("lc").textContent=$("sc").value.replace(".",",")+"%";$("lf").textContent=$("sf").value+"%";$("lt").textContent=R(t);
 $("so").innerHTML='<div><b>'+N(Math.round(ct))+'</b>contatos por mês</div><div><b>'+(Math.round(vd*10)/10).toString().replace(".",",")+'</b>vendas por mês</div><div><b>'+R(rc)+'</b>receita por mês</div><div><b>'+(m?(rc/m).toFixed(1).replace(".",",")+"x":R(rc*12))+'</b>'+(m?"retorno sobre o investimento":"receita em 12 meses")+'</div>'}
$("per").onchange=desenhar;["sv","sc","sf","st"].forEach(function(i){$(i).oninput=sim});$("pr").onclick=function(){window.print()};carregar();
JS;
    $html = '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Resultados</title><style>' . $css . '</style></head><body>'
      . '<div class="top"><div class="in"><div><h1 id="emp">Resultados</h1><p id="sub"></p></div><div class="ctl"><select id="per"><option value="7">7 dias</option><option value="30" selected>30 dias</option><option value="90">90 dias</option></select><button id="pr">Imprimir / PDF</button>'
      . (!empty($cfg['sair']) ? ' <a href="?sair=1" style="color:#cfe8fb;margin-left:10px;font-size:13px">sair</a>' : '') . '</div></div></div><main>'
      . '<div class="kp" id="kp"></div><div class="card roi" id="roi" style="margin-top:14px"></div><div class="g2"><div class="card"><h2>Visitas por dia</h2><p class="s">Pessoas que chegaram ao seu site.</p><div id="g1"></div></div><div class="card"><h2>Contatos por dia</h2><p class="s">Cliques no WhatsApp, no telefone e pedidos de orçamento.</p><div id="g2"></div></div></div>'
      . '<div class="g2"><div class="card"><h2>Do clique à venda</h2><p class="s">O caminho de quem visitou o site.</p><div id="fn"></div></div><div class="card"><h2>De onde vêm as visitas</h2><p class="s">Canais que trazem clientes.</p><div id="or"></div></div></div>'
      . '<div class="g2"><div class="card"><h2>Palavras que trazem clientes</h2><p class="s">O que as pessoas digitam no Google e encontram o seu site.</p><div id="kw"></div></div><div class="card"><h2>Páginas que geram contato</h2><p class="s">E as palavras que levam a cada uma.</p><div id="cl"></div></div></div>'
      . '<div class="g2"><div class="card"><h2>Vendas fechadas</h2><p class="s">Vendas registradas que vieram do site, por origem.</p><div id="vd"></div></div>'
      . '<div class="card sim"><h2>Simulador de retorno</h2><p class="s">Mexa nos números e veja o que o site pode render por mês.</p>'
      . '<label>Visitas por mês: <b id="lv"></b></label><input id="sv" type="range" min="50" max="5000" step="50"><label>Visitas que viram contato: <b id="lc"></b></label><input id="sc" type="range" min="0.5" max="12" step="0.5">'
      . '<label>Contatos que viram venda: <b id="lf"></b></label><input id="sf" type="range" min="5" max="80" step="5"><label>Valor médio de cada serviço: <b id="lt"></b></label><input id="st" type="range" min="50" max="3000" step="10"><div class="out" id="so"></div></div></div>'
      . '<div class="foot" id="fim"></div></main><script>var C=' . wp_json_encode($cfg) . ';' . $js . '</script></body></html>';
    return $html;
}
