<?php
/**
 * Plugin Name: Blog Autopilot Helper
 * Description: Blog Autopilot: campos SEO (Rank Math/Yoast/All in One SEO) pela API, barra de CTA no celular, robots.txt liberado para IAs, /llms.txt e aviso IndexNow (Bing/ChatGPT) ao publicar.
 * Version: 1.14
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
defined('BAP_VERSION') || define('BAP_VERSION', '1.14');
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
    foreach ($keys as $key) {
        register_post_meta('post', $key, array(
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
      .bap-sticky{display:none!important}
      .bap-fx,.bap-fx *{box-sizing:border-box!important;margin:0!important;float:none!important;text-transform:none!important;letter-spacing:normal!important}
      .bap-fx{position:fixed!important;z-index:99999!important;font:600 15px/1.3 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif!important;
        opacity:0;transform:translateY(24px);transition:opacity .35s,transform .35s;pointer-events:none;-webkit-font-smoothing:antialiased}
      .bap-fx.on{opacity:1;transform:none;pointer-events:auto}
      .bap-fx a.bap-go{display:inline-flex!important;align-items:center!important;justify-content:center!important;flex:0 0 auto!important;min-height:44px!important;
        background:#e8590c!important;color:#fff!important;text-decoration:none!important;border:0!important;border-radius:999px!important;padding:0 18px!important;
        font-weight:700!important;font-size:15px!important;line-height:1!important;font-family:inherit!important;white-space:nowrap!important;box-shadow:0 4px 0 #b4440a!important;width:auto!important}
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
      @keyframes bapPulse{0%,100%{box-shadow:0 4px 0 #b4440a,0 0 0 0 rgba(232,89,12,.45)}50%{box-shadow:0 4px 0 #b4440a,0 0 0 10px rgba(232,89,12,0)}}
      .bap-fx.on a.bap-go{animation:bapPulse 2.6s ease-in-out 3}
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
      addEventListener('scroll',function(){var p=scrollY/(document.body.scrollHeight-innerHeight||1);rolou=p>.2;upd()},{passive:true});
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
add_filter('wp_sitemaps_add_provider', function ($p, $name) { return $name === 'users' ? false : $p; }, 10, 2);

// 6b) Vitrine de produtos da Amazon nos artigos de compra (estilo de loja, sem preco/estrelas da Amazon)
add_action('wp_head', function () {
    if (!is_singular()) return;
    $p = get_post();
    if (!$p || strpos((string) $p->post_content, 'bap-amz') === false) return;
    echo '<style id="bap-amz">' . <<<'CSS'
.bap-amz{all:revert;box-sizing:border-box;font-family:inherit;border:1px solid #e3e6e6;border-radius:12px;background:#fff;padding:18px 20px;margin:26px 0;color:#0f1111;line-height:1.5}.bap-amz *{box-sizing:border-box}.bap-amz-h{font-weight:800;font-size:1.15em;margin:0 0 12px}.bap-amz-top{background:#f7fafa;border-color:#d5d9d9}.bap-amz-grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(190px,1fr))}.bap-amz-pick{background:#fff;border:1px solid #e3e6e6;border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:6px}.bap-amz-name{font-weight:700;margin:0;font-size:1em}.bap-amz-stars{color:#de7921;margin:0;font-size:.95em;letter-spacing:1px}.bap-amz-stars b{color:#0f1111;letter-spacing:0}.bap-amz-stars span{color:#565959;letter-spacing:0;font-size:.9em}.bap-amz-for{margin:0;font-size:.92em;color:#333}.bap-amz-badge{display:inline-block;align-self:flex-start;font-size:.75em;font-weight:700;padding:3px 9px;border-radius:4px;background:#232f3e;color:#fff;text-transform:uppercase;letter-spacing:.03em}.bap-amz-b-melhor{background:#c45500}.bap-amz-b-custo{background:#067d62}.bap-amz-b-premium{background:#232f3e}.bap-amz-btn{display:inline-block;text-align:center;background:#ffd814;border:1px solid #fcd200;color:#0f1111 !important;text-decoration:none !important;font-weight:700;border-radius:999px;padding:10px 16px;margin-top:auto;font-size:.95em;box-shadow:0 2px 5px rgba(213,217,217,.5)}.bap-amz-btn:hover{background:#f7ca00}.bap-amz-big{display:block;max-width:360px;margin:14px 0 0;padding:13px 18px;font-size:1.02em}.bap-amz-sm{padding:6px 12px;font-size:.85em}.bap-amz-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}.bap-amz table{width:100%;border-collapse:collapse;font-size:.93em;margin:0}.bap-amz th,.bap-amz td{border-bottom:1px solid #e3e6e6;padding:9px 8px;text-align:left;vertical-align:middle}.bap-amz thead th{background:#f0f2f2;font-weight:700}.bap-amz-card{position:relative}.bap-amz-title{margin:8px 0 4px !important;font-size:1.25em !important}.bap-amz-pc{display:grid;gap:10px;grid-template-columns:1fr 1fr;margin:10px 0}.bap-amz-pc ul{margin:4px 0 0;padding-left:18px}.bap-amz-pro{color:#067d62;font-weight:700;margin:0}.bap-amz-con{color:#b12704;font-weight:700;margin:0}.bap-amz-specs{margin-top:8px !important}.bap-amz-specs caption{text-align:left;font-weight:700;padding:6px 0}.bap-amz-specs th{width:42%;background:#f7fafa;font-weight:600}.bap-amz-disc{font-size:.78em;color:#565959;margin:10px 0 0}.bap-amz-how{font-size:.95em;color:#333}@media(max-width:600px){.bap-amz{padding:14px;border-radius:10px}.bap-amz-pc{grid-template-columns:1fr}.bap-amz-big{max-width:none}}
CSS
    . '</style>';
}, 50);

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
