<?php
/**
 * Plugin Name: Blog Autopilot Helper
 * Description: Blog Autopilot: campos SEO (Rank Math/Yoast/All in One SEO) pela API, barra de CTA no celular, robots.txt liberado para IAs, /llms.txt e aviso IndexNow (Bing/ChatGPT) ao publicar.
 * Version: 3.13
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
defined('BAP_VERSION') || define('BAP_VERSION', '3.13');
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
                  'Claude-SearchBot', 'Claude-User', 'Google-Extended', 'Bingbot', 'Applebot', 'Applebot-Extended',
                  'DuckAssistBot', 'Amazonbot', 'meta-externalagent', 'MistralAI-User', 'cohere-ai');
    $out = "\n# Blog Autopilot: AI search crawlers\n";
    foreach ($bots as $b) { $out .= "User-agent: $b\nAllow: /\n\n"; }
    return $output . $out;
}, 99, 2);

// 4) /llms.txt: indice do site para modelos de IA (prioridade 1: vence o llms.txt vazio de plugins de SEO)
add_action('init', function () {
    $path = trim(parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH), '/');
    if ($path !== 'llms.txt') return;
    nocache_headers();
    header('Content-Type: text/plain; charset=utf-8');
    echo '# ' . get_bloginfo('name') . "\n\n> " . get_bloginfo('description') . "\n\n";
    echo "## Sitemap\n\n- " . home_url('/sitemap.xml') . "\n\n";
    $cats = get_categories(array('hide_empty' => true, 'number' => 30));
    if ($cats) { echo "## Topics\n\n"; foreach ($cats as $c) { echo '- [' . $c->name . '](' . get_category_link($c) . ")\n"; } echo "\n"; }
    $pages = get_pages(array('number' => 30));
    if ($pages) { echo "## Pages\n\n"; foreach ($pages as $pg) { echo '- [' . html_entity_decode(get_the_title($pg)) . '](' . get_permalink($pg) . ")\n"; } echo "\n"; }
    echo "## Articles\n\n";
    $posts = get_posts(array('numberposts' => 200, 'post_status' => 'publish'));
    foreach ($posts as $p) {
        $desc = wp_strip_all_tags(get_the_excerpt($p));
        echo '- [' . html_entity_decode(get_the_title($p)) . '](' . get_permalink($p) . '): ' . mb_substr($desc, 0, 160) . "\n";
    }
    exit;
}, 1);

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
            $ap = $req->get_param('adsense_pub');   // ex.: pub-1234567890123456 (identificador publico do AdSense)
            if (is_string($ap) && preg_match('/^pub-\d{10,20}$/', $ap)) update_option('bap_adsense_pub', $ap);
            $rl = $req->get_param('rodape_legal');   // links fixos no fim de todas as paginas (ex.: privacidade e termos)
            if (is_array($rl)) {
                $lim = array();
                foreach (array_slice($rl, 0, 6) as $i) {
                    if (!empty($i['t']) && !empty($i['u'])) $lim[] = array('t' => sanitize_text_field($i['t']), 'u' => esc_url_raw($i['u']));
                }
                update_option('bap_rodape_legal', $lim);
            }
            return array('cta_estilo' => get_option('bap_cta_estilo', 'ambos'), 'rodape_legal' => get_option('bap_rodape_legal', array()));
        },
    ));
});
add_action('wp_head', function () {   // codigo do AdSense (verificacao do site + anuncios automaticos)
    $p = get_option('bap_adsense_pub', '');
    if (!$p || is_admin()) return;
    echo '<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-' . esc_attr($p) . '" crossorigin="anonymous"></script>' . "\n";
}, 1);
add_action('init', function () {   // /ads.txt do AdSense
    $p = get_option('bap_adsense_pub', '');
    if (!$p || !isset($_SERVER['REQUEST_URI']) || strtok($_SERVER['REQUEST_URI'], '?') !== '/ads.txt') return;
    header('Content-Type: text/plain; charset=utf-8');
    echo 'google.com, ' . $p . ', DIRECT, f08c47fec0942fa0' . "\n";
    exit;
});
add_action('wp_footer', function () {
    $l = get_option('bap_rodape_legal', array());
    if (!is_array($l) || !$l) return;
    echo '<p class="bap-legal" style="text-align:center;font-size:13px;margin:0;padding:14px 12px;position:relative;z-index:2;background:inherit">';
    $x = array();
    foreach ($l as $i) $x[] = '<a href="' . esc_url($i['u']) . '">' . esc_html($i['t']) . '</a>';
    echo implode(' &middot; ', $x) . '</p>';
}, 5);
add_action('wp_head', function () {
    if (!is_singular('post')) return;
    ?>
    <style>
      .bap-summary{background:#f5f5f4;border-radius:12px;padding:6px 20px;margin:20px 0}
      .bap-cta a:hover{filter:brightness(1.08);transform:translateY(-1px)}
      .bap-cta a[rel*="sponsored"]{background:linear-gradient(180deg,#ff7a1a,#e8590c)!important;font-size:1.12em!important;padding:16px 34px!important;border-radius:12px!important;box-shadow:0 6px 0 #b4440a,0 12px 26px rgba(232,89,12,.38)!important;animation:bapBtn 2.2s ease-in-out infinite}
      /* o link da FOTO do produto nao e botao: sem fundo, sombra, margem interna nem pulso (antes herdava o estilo do botao laranja) */
      .bap-cta a[rel*="sponsored"]:has(img),.bap-cta a.bap-imglink{background:none!important;box-shadow:none!important;padding:0!important;border-radius:0!important;animation:none!important;font-size:inherit!important;filter:none!important;transform:none!important}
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
.bap-lx{all:revert;box-sizing:border-box;font-family:inherit;border:1px solid #e3e6e6;border-radius:12px;background:#fff;padding:18px 20px;margin:26px 0;color:#0f1111;line-height:1.5}.bap-lx *{box-sizing:border-box}.bap-lx p{margin:.4em 0}.bap-lx ul,.bap-lx ol{margin:.3em 0;padding-left:20px}.bap-lx-h{font-weight:800;font-size:1.12em;margin:0 0 10px!important}.bap-lx-mut{color:#565959;font-size:.9em}.bap-lx-grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(190px,1fr))}.bap-lx-pick{background:#fff;border:1px solid #e3e6e6;border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:4px}.bap-lx-loja-top{background:#f7fafa;border-color:#d5d9d9}.bap-lx-name{font-weight:700;margin:0}.bap-lx-for{font-size:.93em;color:#333}.bap-lx-stars{color:#de7921;letter-spacing:1px}.bap-lx-badge{display:inline-block;align-self:flex-start;font-size:.72em;font-weight:700;padding:3px 9px;border-radius:4px;background:#232f3e;color:#fff;text-transform:uppercase;letter-spacing:.03em}.bap-lx-b-melhor{background:#c45500}.bap-lx-b-custo{background:#067d62}.bap-lx-b-premium{background:#232f3e}.bap-lx-btn{display:inline-block;text-align:center;background:#ffd814;border:1px solid #fcd200;color:#0f1111!important;text-decoration:none!important;font-weight:700;border-radius:999px;padding:10px 18px;margin-top:auto;font-size:.95em;box-shadow:0 2px 5px rgba(0,0,0,.08);cursor:pointer}.bap-lx-btn:hover{filter:brightness(.96)}.bap-lx-big{display:block;max-width:380px;margin:14px 0 0;padding:13px 18px;font-size:1.02em}.bap-lx-sm{padding:6px 12px;font-size:.85em}.bap-lx-green{background:#16a34a;border-color:#15803d;color:#fff!important}.bap-lx-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}.bap-lx table{width:100%;border-collapse:collapse;font-size:.93em;margin:0}.bap-lx th,.bap-lx td{border-bottom:1px solid #e3e6e6;padding:9px 8px;text-align:left;vertical-align:middle}.bap-lx thead th{background:#f0f2f2}.bap-lx-title{margin:6px 0 4px!important;font-size:1.25em!important;line-height:1.25!important}.bap-lx-pc{display:grid;gap:10px;grid-template-columns:1fr 1fr;margin:10px 0}.bap-lx-pro{color:#067d62;font-weight:700}.bap-lx-con{color:#b12704;font-weight:700}.bap-lx-specs{margin-top:8px!important}.bap-lx-specs caption{text-align:left;font-weight:700;padding:6px 0}.bap-lx-specs th{width:42%;background:#f7fafa;font-weight:600}.bap-lx-disc{font-size:.78em!important;color:#565959}.bap-lx-how{font-size:.95em;color:#333}.bap-lx-rev{border:0;border-top:4px solid #111;border-radius:0;background:#faf8f3;padding:22px}.bap-lx-kicker{font-size:.78em;font-weight:800;letter-spacing:.06em;text-transform:uppercase;color:#b45309;margin:0!important}.bap-lx-kicker2{font-weight:800;margin:14px 0 4px!important}.bap-lx-verdict{font-size:1.05em;font-style:italic}.bap-lx-also{border-top:1px solid #e7e2d6;margin-top:14px;padding-top:6px}.bap-lx-also a{color:#b45309;font-weight:700}.bap-lx-rank-top{background:#0f172a;color:#f8fafc;border:0}.bap-lx-rank-top .bap-lx-disc{color:#94a3b8}.bap-lx-ol{list-style:none;padding:0!important}.bap-lx-ol a{display:flex;align-items:center;gap:12px;color:#f8fafc!important;text-decoration:none!important;padding:8px 0;border-bottom:1px solid #1e293b}.bap-lx-n{width:28px;height:28px;border-radius:50%;background:#f59e0b;color:#0f172a;font-weight:800;display:grid;place-items:center;flex:none}.bap-lx-rn{flex:1}.bap-lx-score{font-weight:800;background:#22c55e;color:#04210f;border-radius:6px;padding:2px 8px}.bap-lx-rhead{display:flex;align-items:center;gap:12px}.bap-lx-big-n{font-size:2.4em;font-weight:900;color:#cbd5e1;line-height:1}.bap-lx-rhead>div{flex:1}.bap-lx-score-big{font-size:1.3em;padding:6px 10px}.bap-lx-bars{display:grid;gap:6px;margin:10px 0}.bap-lx-bar{display:grid;grid-template-columns:minmax(90px,30%) 1fr 34px;align-items:center;gap:8px;font-size:.9em}.bap-lx-bar i{height:8px;background:#e5e7eb;border-radius:9px;overflow:hidden}.bap-lx-bar b{display:block;height:100%;background:#22c55e}.bap-lx-bar em{font-style:normal;font-weight:700;text-align:right}.bap-lx-cmp th{background:#f8fafc;white-space:nowrap}.bap-lx-cmp thead th{vertical-align:bottom}.bap-lx-ok{color:#16a34a;font-weight:800;font-size:1.1em}.bap-lx-x{color:#dc2626;font-weight:800}.bap-lx-mini{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(230px,1fr))}.bap-lx-mini .bap-lx{margin:0}.bap-lx-dig{background:linear-gradient(135deg,#f0fdf4,#fff);border-color:#bbf7d0}.bap-lx-dhead{display:flex;gap:16px;align-items:flex-start}.bap-lx-dhead>div:first-child{flex:1}.bap-lx-dscore{text-align:center;background:#16a34a;color:#fff;border-radius:12px;padding:10px 14px;min-width:96px}.bap-lx-dscore b{font-size:2em;display:block;line-height:1}.bap-lx-dscore span{color:#fde68a;display:block}.bap-lx-dscore small{font-size:.7em;opacity:.9}.bap-lx-cols{display:grid;gap:16px;grid-template-columns:1fr 1fr}.bap-lx-guar{background:#fefce8;border:1px dashed #eab308;border-radius:8px;padding:10px 12px}.bap-lx-verdict-box{background:#f8fafc;border-radius:10px;padding:14px;margin-top:12px}.bap-lx-bridge{border:2px solid #16a34a;background:#fff}.bap-lx-problem{font-weight:700;color:#b91c1c}.bap-lx-checks{list-style:none;padding:0!important}.bap-lx-checks li{padding-left:28px;position:relative;margin:6px 0}.bap-lx-checks li::before{content:"✓";position:absolute;left:0;top:-1px;width:20px;height:20px;border-radius:50%;background:#16a34a;color:#fff;font-size:.8em;display:grid;place-items:center}.bap-lx-local{background:#0b3b5c;color:#fff;border:0}.bap-lx-local .bap-lx-mut{color:#cfe3f1}.bap-lx-row{display:flex;flex-wrap:wrap;gap:10px;margin-top:10px}.bap-lx-wa{background:#25d366;border-color:#1ebe5b;color:#fff!important}.bap-lx-tel{background:#fff;border-color:#fff}.bap-lx-steps{counter-reset:s;list-style:none;padding:0!important}.bap-lx-steps li{counter-increment:s;padding-left:38px;position:relative;margin:10px 0}.bap-lx-steps li::before{content:counter(s);position:absolute;left:0;top:-2px;width:28px;height:28px;border-radius:50%;background:#f59e0b;color:#111;font-weight:800;display:grid;place-items:center}.bap-lx-tags span{display:inline-block;background:#eef2f7;border-radius:99px;padding:4px 12px;margin:3px;font-size:.9em}.bap-lead-form{display:grid;gap:8px}.bap-lead-form input,.bap-lead-form textarea{width:100%;font:inherit;font-size:16px;padding:12px;border:1px solid #cbd5e1;border-radius:8px;color:#111;background:#fff}.bap-hp{position:absolute!important;left:-9999px!important}.bap-lead-ok{background:#dcfce7;color:#14532d;border-radius:8px;padding:10px}.bap-lx-orc .bap-lx-cols{align-items:start}.bap-lx-cta-meio{padding:16px 18px}.bap-sv-hero{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,1fr);gap:22px;align-items:center;background:linear-gradient(135deg,#0b3b5c 0%,#0f5e8c 60%,#1277b0 100%);color:#fff;border:0;border-radius:18px;padding:clamp(20px,3.5vw,34px);box-shadow:0 14px 34px rgba(11,59,92,.28)}.bap-sv-kicker{display:inline-block;background:rgba(255,255,255,.15);border-radius:99px;padding:4px 12px;font-weight:700;font-size:.85em;margin:0 0 8px!important}.bap-sv-title{font-size:clamp(21px,2.6vw,28px);font-weight:800;line-height:1.2;margin:0 0 10px!important}.bap-sv-check{list-style:none;padding:0!important;margin:6px 0 0!important;display:grid;gap:5px}.bap-sv-check li{padding-left:26px;position:relative}.bap-sv-check li::before{content:"✓";position:absolute;left:0;top:0;width:19px;height:19px;border-radius:50%;background:#22c55e;color:#fff;font-size:.75em;font-weight:900;display:grid;place-items:center}.bap-sv-act{display:flex;flex-direction:column;gap:10px}.bap-sv-act .bap-lx-btn{margin:0;width:100%}.bap-sv-big{font-size:1.08em!important;padding:15px 18px!important;box-shadow:0 8px 20px rgba(37,211,102,.35)!important}.bap-sv-link{color:#cfe8fb!important;text-align:center;font-size:.9em}.bap-sv-sec{border:0;padding:clamp(18px,3vw,28px);background:#fff}.bap-sv-alt{background:#f1f6fb;border-radius:18px}.bap-sv-h{font-size:clamp(20px,2.4vw,26px);font-weight:800;margin:0 0 14px!important;color:#0b3b5c}.bap-sv-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(210px,1fr))}.bap-sv-card{position:relative;background:#fff;border:1px solid #dbe7f1;border-radius:14px;padding:18px 16px 14px 56px;box-shadow:0 2px 8px rgba(15,94,140,.06);transition:transform .15s,box-shadow .15s}.bap-sv-card:hover{transform:translateY(-2px);box-shadow:0 10px 22px rgba(15,94,140,.14)}.bap-sv-ic{position:absolute;left:16px;top:18px;width:28px;height:28px;border-radius:9px;background:#e0f2fe;color:#0f5e8c;font-weight:900;display:grid;place-items:center}.bap-sv-ct{font-weight:800;margin:0 0 4px!important;color:#0b3b5c}.bap-sv-steps{list-style:none;padding:0!important;margin:0!important;display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(180px,1fr))}.bap-sv-steps li{background:#fff;border-radius:14px;padding:16px;display:flex;gap:12px;align-items:flex-start;box-shadow:0 2px 8px rgba(15,94,140,.06)}.bap-sv-steps li span{flex:none;width:34px;height:34px;border-radius:50%;background:#f59e0b;color:#111;font-weight:900;display:grid;place-items:center}.bap-sv-steps li p{margin:4px 0 0!important}.bap-sv-chips span{display:inline-block;background:#eef5fb;border:1px solid #dbe7f1;border-radius:99px;padding:5px 12px;margin:4px;font-size:.9em}.bap-sv-final{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0;padding:0;border:0;border-radius:18px;overflow:hidden;box-shadow:0 14px 34px rgba(11,59,92,.22)}.bap-sv-fl{background:linear-gradient(135deg,#0b3b5c,#0f5e8c);color:#fff;padding:clamp(20px,3vw,30px)}.bap-sv-fl .bap-lx-btn{margin-top:16px}.bap-sv-fr{background:#fff;padding:clamp(20px,3vw,30px)}.bap-sv-banner{display:flex;align-items:center;gap:16px;flex-wrap:wrap;background:#fff8e1;border:1px solid #fde68a;border-left:6px solid #f59e0b;border-radius:14px;padding:16px 18px}.bap-sv-bi{flex:none;width:46px;height:46px;border-radius:50%;background:#25d366;display:grid;place-items:center;font-size:1.3em}.bap-sv-bt{flex:1;min-width:180px}.bap-sv-bh{font-weight:800;font-size:1.08em;margin:0!important;color:#7c2d12}.bap-sv-bs{margin:2px 0 0!important;color:#78350f;font-size:.92em}.bap-sv-ba{display:flex;gap:8px;flex-wrap:wrap}.bap-sv-ba .bap-lx-btn{margin:0}.bap-sv-ghost{background:#fff;border-color:#f59e0b}@media(max-width:700px){.bap-sv-hero,.bap-sv-final{grid-template-columns:1fr}.bap-sv-ba{width:100%}.bap-sv-ba .bap-lx-btn{flex:1}}.bap-lx-cta-meio .bap-lx-h{margin:0 0 4px!important}.bap-landing{padding:0;border:0;border-radius:0;background:transparent;margin:0}.bap-landing h1{font-size:clamp(30px,5vw,48px)!important;line-height:1.08!important;margin:.2em 0 .3em!important;color:#fff!important}.bap-landing h2{font-size:clamp(24px,3.4vw,34px)!important;line-height:1.15!important;margin:0 0 18px!important}.bap-lp-hero{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:28px;align-items:center;background:linear-gradient(135deg,#0b3b5c,#0f5e8c);color:#fff;border-radius:18px;padding:clamp(22px,4vw,48px)}.bap-lp-kicker{display:inline-block;background:rgba(255,255,255,.14);border-radius:99px;padding:4px 12px;font-weight:700;font-size:.85em;margin:0}.bap-lp-sub{font-size:1.15em;color:#dbeafe}.bap-lp-big{font-size:1.08em;padding:14px 24px}.bap-lp-gar{list-style:none;padding:0!important;margin:16px 0 0!important;display:grid;gap:6px}.bap-lp-gar li{padding-left:26px;position:relative}.bap-lp-gar li::before{content:"✓";position:absolute;left:0;color:#4ade80;font-weight:900}.bap-lp-hero-form{background:#fff;color:#111;border-radius:14px;padding:20px;box-shadow:0 18px 40px rgba(0,0,0,.25)}.bap-lp-hero-form .bap-lx-mut{color:#475569}.bap-lp-sec{padding:clamp(26px,4vw,48px) 4px}.bap-lp-alt{background:#f1f5f9;border-radius:18px;padding:clamp(22px,4vw,44px)}.bap-lp-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}.bap-lp-card{background:#fff;border:1px solid #e2e8f0;border-radius:14px;padding:18px}.bap-lp-card h3{margin:0 0 6px!important;font-size:1.15em!important}.bap-lp-card a{font-weight:700;color:#0f5e8c}.bap-lp-steps li{font-size:1.05em}.bap-lp-faq details{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:12px 16px;margin:8px 0}.bap-lp-faq summary{font-weight:700;cursor:pointer}.bap-lp-final{text-align:center;background:#0b3b5c;color:#fff;border-radius:18px;padding:clamp(24px,4vw,48px);margin:10px 0 30px}.bap-lp-final h2{color:#fff!important}.bap-lp-final .bap-lx-row{justify-content:center}@media(max-width:760px){.bap-lp-hero{grid-template-columns:1fr}}.bap-barra{position:fixed;left:0;right:0;bottom:0;z-index:99998;display:none;gap:0;background:#0b3b5c;box-shadow:0 -4px 16px rgba(0,0,0,.2);padding-bottom:env(safe-area-inset-bottom)}.bap-barra a{flex:1;text-align:center;color:#fff!important;text-decoration:none!important;font:700 15px/1.2 system-ui,sans-serif;padding:14px 6px}.bap-barra a.bap-b-wa{background:#25d366}.bap-barra a.bap-b-orc{background:#f59e0b;color:#111!important}@media(max-width:820px){.bap-barra{display:flex}body.bap-tem-barra{padding-bottom:58px}}@media(max-width:600px){.bap-lx{padding:14px;border-radius:10px}.bap-lx-pc,.bap-lx-cols{grid-template-columns:1fr}.bap-lx-big{max-width:none}.bap-lx-dhead{flex-direction:column}}.bap-lx-card .bap-lx-big{background:linear-gradient(180deg,#ff9a1f,#ea580c)!important;border:0!important;color:#fff!important;font-weight:900;border-radius:12px;max-width:none;padding:15px 18px!important;box-shadow:0 6px 16px rgba(234,88,12,.4)}.bap-lx-card .bap-lx-big::after{content:" →"}.bap-lx-sm{background:linear-gradient(180deg,#ff9a1f,#ea580c)!important;border:0!important;color:#fff!important;font-weight:800}.bap-lx-pimg{display:block;margin:10px 0;border-radius:12px;overflow:hidden;box-shadow:0 4px 14px rgba(0,0,0,.15)}.bap-lx-pimg img{display:block;width:100%;height:auto;transition:transform .3s}.bap-lx-pimg:hover img{transform:scale(1.03)}.bap-hr{background:linear-gradient(135deg,#fff7ed,#fff);border:2px solid #fb923c!important;box-shadow:0 10px 30px rgba(234,88,12,.15);padding:20px!important}.bap-hr-tag{display:inline-block;background:#ea580c;color:#fff;font-weight:800;border-radius:99px;padding:5px 14px;margin:0 0 12px!important;font-size:.95em}.bap-hr-main{display:grid;grid-template-columns:minmax(0,.9fr) minmax(0,1.3fr);gap:18px;align-items:center}.bap-hr-main:not(:has(.bap-hr-img)){grid-template-columns:1fr}.bap-hr-img{display:block;border-radius:12px;overflow:hidden;box-shadow:0 6px 18px rgba(0,0,0,.18)}.bap-hr-img img{display:block;width:100%;height:100%;max-height:300px;object-fit:cover;transition:transform .3s}.bap-hr-img:hover img{transform:scale(1.05)}.bap-hr-name{font-size:1.45em;font-weight:900;line-height:1.2;margin:.3em 0!important}.bap-hr-st span{color:#565959;font-size:.9em}.bap-hr-v{font-size:1.02em;color:#222}.bap-hr-go{display:block;text-align:center;background:linear-gradient(180deg,#ff9a1f,#ea580c);color:#fff!important;font-weight:900;font-size:1.15em;text-decoration:none!important;border-radius:12px;padding:16px 20px;margin:14px 0 8px;box-shadow:0 8px 20px rgba(234,88,12,.45);animation:bapHr 2.2s ease-in-out infinite}.bap-hr-go:hover{filter:brightness(1.07);transform:translateY(-1px)}@keyframes bapHr{0%,100%{transform:scale(1)}50%{transform:scale(1.025)}}.bap-hr-chips{list-style:none!important;padding:0!important;margin:0!important;display:flex;flex-wrap:wrap;gap:6px 14px;font-size:.88em;color:#374151}.bap-hr-chips li::before{content:"✓ ";color:#16a34a;font-weight:900}.bap-hr-more{font-weight:800;margin:16px 0 8px!important}.bap-hr-row{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}.bap-hr-mini{background:#fff;border:1px solid #fed7aa;border-radius:12px;padding:12px;display:flex;flex-direction:column;gap:4px}.bap-hr-go2{font-size:1em;padding:11px 14px;margin:8px 0 0;animation:none;box-shadow:0 4px 12px rgba(234,88,12,.3)}@media(max-width:700px){.bap-hr-main{grid-template-columns:1fr}.bap-hr-go{font-size:1.08em}}@media(prefers-reduced-motion:reduce){.bap-hr-go{animation:none}}.bap-hm{font-family:inherit}.bap-hm h2{font-size:clamp(18px,2.2vw,22px)!important;font-weight:800!important;margin:0 0 12px!important}.bap-hm-hero{border-radius:14px;padding:clamp(18px,3vw,30px) clamp(18px,3.4vw,34px);margin:0 0 6px}.bap-hm-kicker{display:inline-block;border-radius:99px;padding:4px 12px;font-weight:700;font-size:.85em;margin:0 0 8px!important}.bap-hm h1{font-size:clamp(23px,3vw,32px)!important;line-height:1.18!important;font-weight:800!important;margin:.1em 0 .25em!important}.bap-hm-sub{font-size:1em;max-width:720px;margin:0!important}.bap-hm-selos{list-style:none;padding:0!important;margin:14px 0 0!important;display:flex;flex-wrap:wrap;gap:8px 18px}.bap-hm-selos li::before{content:"✓ ";font-weight:900}.bap-hm-sec{padding:clamp(14px,2.4vw,24px) 0}.bap-hm-alt{background:#f6f7f9;border-radius:18px;padding:clamp(20px,4vw,36px)}.bap-hm-grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}.bap-hm-card{display:flex;flex-direction:column;background:#fff;border:1px solid #e5e7eb;border-radius:14px;overflow:hidden;text-decoration:none!important;color:inherit!important;transition:transform .15s,box-shadow .15s}.bap-hm-card:hover{transform:translateY(-3px);box-shadow:0 12px 26px rgba(0,0,0,.1)}.bap-hm-img{position:relative;aspect-ratio:16/9;background:#eef2f7;overflow:hidden}.bap-hm-img img{width:100%;height:100%;object-fit:cover;display:block}.bap-hm-noimg{width:100%;height:100%}.bap-hm-tag{position:absolute;left:10px;top:10px;background:rgba(17,24,39,.85);color:#fff;font-size:.72em;font-weight:700;border-radius:6px;padding:3px 8px;text-transform:uppercase;letter-spacing:.03em}.bap-hm-ct{padding:14px 16px 16px;display:flex;flex-direction:column;gap:6px;flex:1}.bap-hm-ct h3{font-size:1.08em!important;line-height:1.3!important;margin:0!important;font-weight:800!important}.bap-hm-ct p{margin:0!important;color:#4b5563;font-size:.93em;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}.bap-hm-go{margin-top:auto;font-weight:800;font-size:.92em}.bap-hm-dest{display:grid;gap:18px;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr)}.bap-hm-big h3{font-size:1.45em!important}.bap-hm-lado{display:grid;gap:18px}.bap-hm-big .bap-hm-img{flex:1 1 auto;aspect-ratio:auto;min-height:190px}.bap-hm-big .bap-hm-img img{position:absolute;inset:0}.bap-hm-mini .bap-hm-img{aspect-ratio:21/9}.bap-hm-chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}.bap-hm-chips a{border-radius:99px;padding:7px 14px;font-weight:700;font-size:.9em;text-decoration:none!important}.bap-hm-passos{list-style:none;padding:0!important;margin:0!important;display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}.bap-hm-passos li{display:flex;gap:12px;align-items:flex-start;background:#fff;border-radius:14px;padding:16px;border:1px solid #e5e7eb}.bap-hm-passos span{flex:none;width:34px;height:34px;border-radius:50%;display:grid;place-items:center;font-weight:900}.bap-hm-passos p{margin:4px 0 0!important}.bap-hm-aviso{font-size:.82em;color:#6b7280;text-align:center;margin:10px 0 30px!important}.bap-hm-portal .bap-hm-hero{background:linear-gradient(135deg,#0f3d2e,#14532d 55%,#166534);color:#fff}.bap-hm-portal .bap-hm-kicker{background:rgba(255,255,255,.15)}.bap-hm-portal .bap-hm-sub{color:#dcfce7}.bap-hm-portal .bap-hm-go{color:#15803d}.bap-hm-portal .bap-hm-selos li::before{color:#86efac}.bap-hm-portal .bap-hm-chips2 a{background:#ecfdf5;color:#065f46!important;border:1px solid #a7f3d0}.bap-hm-portal .bap-hm-passos span{background:#16a34a;color:#fff}.bap-hm-vitrine .bap-hm-hero{background:linear-gradient(135deg,#131921,#232f3e);color:#fff}.bap-hm-vitrine .bap-hm-kicker{background:#febd69;color:#131921}.bap-hm-vitrine .bap-hm-sub{color:#e5e7eb}.bap-hm-vitrine .bap-hm-chips a{background:#fff;color:#131921!important}.bap-hm-vitrine .bap-hm-selos li::before{color:#febd69}.bap-hm-vitrine .bap-hm-shop .bap-hm-go{display:block;text-align:center;background:#ffd814;border:1px solid #fcd200;border-radius:99px;padding:9px;color:#0f1111}.bap-hm-vitrine .bap-hm-tag{background:#c45500}.bap-hm-vitrine .bap-hm-passos span{background:#febd69;color:#131921}.bap-hm-portal .bap-hm-hero,.bap-hm-vitrine .bap-hm-hero{background:none!important;color:inherit!important;padding:0!important;margin:0 0 8px!important;border-radius:0!important}.bap-hm-portal .bap-hm-hero .bap-hm-kicker,.bap-hm-portal .bap-hm-hero .bap-hm-sub,.bap-hm-portal .bap-hm-hero .bap-hm-selos,.bap-hm-vitrine .bap-hm-hero .bap-hm-kicker,.bap-hm-vitrine .bap-hm-hero .bap-hm-sub,.bap-hm-vitrine .bap-hm-hero .bap-hm-selos{display:none!important}.bap-hm-portal .bap-hm-hero h1,.bap-hm-vitrine .bap-hm-hero h1{font-size:clamp(20px,2.4vw,26px)!important;margin:0!important}.bap-hm-portal .bap-hm-hero,.bap-hm-vitrine .bap-hm-hero{position:absolute!important;width:1px!important;height:1px!important;overflow:hidden!important;clip:rect(0,0,0,0)!important;margin:0!important;padding:0!important;border:0!important}.bap-hm-portal,.bap-hm-vitrine{margin-top:0!important;padding-top:0!important}.bap-hm-portal>.bap-hm-sec:first-of-type,.bap-hm-vitrine>.bap-hm-sec:first-of-type{margin-top:0!important;padding-top:0!important}@media(max-width:760px){.bap-hm-dest{grid-template-columns:1fr}.bap-hm-hero{padding:24px 18px;border-radius:14px}.bap-hm h1{font-size:28px!important}.bap-hm-grid{grid-template-columns:1fr}}.bap-hm-jornal .bap-hm-hero{background:#fff;border:0;border-bottom:4px solid #111;border-radius:0;padding:24px 0}.bap-hm-jornal .bap-hm-kicker{background:#b91c1c;color:#fff}.bap-hm-jornal h1{font-family:Georgia,serif!important}.bap-hm-jn{display:grid;gap:26px;grid-template-columns:minmax(0,1.7fr) minmax(0,1fr)}.bap-hm-ult{margin:0!important;padding:0 0 0 22px!important}.bap-hm-ult li{padding:10px 0;border-bottom:1px solid #e5e7eb;font-weight:700}.bap-hm-ult a{text-decoration:none!important}.bap-hm-jornal .bap-hm-go{color:#b91c1c}.bap-hm-jornal .bap-hm-chips2 a{background:#f3f4f6;color:#111!important}.bap-hm-mosaico .bap-hm-hero{background:linear-gradient(135deg,#312e81,#6d28d9);color:#fff}.bap-hm-mosaico .bap-hm-kicker{background:rgba(255,255,255,.18)}.bap-hm-mosaico .bap-hm-sub{color:#ede9fe}.bap-hm-mosaico .bap-hm-selos li::before{color:#c4b5fd}.bap-hm-blocos{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}.bap-hm-bloco{display:flex;align-items:flex-end;min-height:130px;border-radius:16px;padding:16px;color:#fff!important;text-decoration:none!important;font-weight:800;font-size:1.15em}.bap-hm-b0{background:linear-gradient(135deg,#0ea5e9,#2563eb)}.bap-hm-b1{background:linear-gradient(135deg,#f97316,#ea580c)}.bap-hm-b2{background:linear-gradient(135deg,#10b981,#047857)}.bap-hm-b3{background:linear-gradient(135deg,#ec4899,#be185d)}.bap-hm-mosaico .bap-hm-go{color:#6d28d9}.bap-hm-classico .bap-hm-hero{background:#fafaf9;border:1px solid #e7e5e4;color:#1c1917}.bap-hm-classico .bap-hm-kicker{background:#e7e5e4}.bap-hm-classico .bap-hm-go{color:#0f766e}.bap-hm-linhas{display:grid;gap:16px}.bap-hm-linha{display:grid;grid-template-columns:200px 1fr;gap:16px;text-decoration:none!important;color:inherit!important;border-bottom:1px solid #e7e5e4;padding-bottom:16px}.bap-hm-limg{aspect-ratio:4/3;background:#eef2f7;border-radius:12px;overflow:hidden}.bap-hm-limg img{width:100%;height:100%;object-fit:cover}.bap-hm-lct h3{margin:4px 0!important;font-size:1.15em!important;font-weight:800!important}.bap-hm-lct p{margin:0 0 6px!important;color:#57534e}.bap-hm-tag2{font-size:.72em;font-weight:800;text-transform:uppercase;letter-spacing:.04em;color:#0f766e}@media(max-width:700px){.bap-hm-jn{grid-template-columns:1fr}.bap-hm-linha{grid-template-columns:110px 1fr}}.bap-lx-dest{display:grid;grid-template-columns:auto 1fr;gap:18px;align-items:start;border:2px solid #16a34a;border-radius:16px;padding:18px;margin:18px 0;background:#f0fdf4}@media(max-width:600px){.bap-lx-dest{grid-template-columns:1fr}}.bap-lx-caixa{border:1px solid #d1d5db;border-radius:14px;padding:16px;margin:18px 0;background:#fff}.bap-lx-caixa-h{display:flex;justify-content:space-between;gap:10px;align-items:center;margin-bottom:8px}.bap-lx-nota{font-weight:800;color:#b45309}.bap-lx-faixa{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;justify-content:space-between;background:#ecfdf5;border:1px solid #a7f3d0;border-radius:12px;padding:12px 16px;margin:16px 0}.bap-lx-faixa2{background:#f8fafc;border-left:5px solid #16a34a;border-radius:10px;padding:14px 18px;margin:22px 0}.page .inside-article:has(.bap-hm){padding:14px!important}.page .inside-article:has(.bap-hm) .entry-header{display:none}.bap-hm-selos{margin:8px 0 0!important;font-size:.9em}.bap-hm-kicker{font-size:.78em!important;padding:3px 10px!important}.bap-hm-classico .bap-hm-linha{grid-template-columns:150px 1fr;gap:14px;padding-bottom:12px}.bap-hm-lct h3{font-size:1.05em!important}.bap-hm-lct p{font-size:.9em;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.bap-hm-ct h3{font-size:1em!important}.bap-hm-big h3{font-size:1.25em!important}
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
    $termo = trim(mb_strtolower(preg_replace('/\s+/u', ' ', sanitize_text_field((string) $r->get_param('t')))));
    if (mb_strlen($termo) > 80 || strpos($termo, '{') !== false) $termo = '';
    $fonte = preg_match('~google\.~', $ref) ? 'google' : (preg_match('~bing\.|duckduckgo|yahoo~', $ref) ? 'outras_buscas' : (preg_match('~facebook|instagram|whatsapp|t\.co|linkedin~', $ref) ? 'redes' : ($ref ? 'outros_sites' : 'direto')));
    $v = get_option('bap_visitas', array());
    if (!is_array($v)) $v = array();
    $d = gmdate('Y-m-d'); $m = gmdate('Y-m');
    if (!isset($v['dias'])) $v['dias'] = array();
    $v['dias'][$d] = (isset($v['dias'][$d]) ? (int) $v['dias'][$d] : 0) + 1;
    $v['dias'] = array_slice($v['dias'], -800, null, true);
    $hh = gmdate('Y-m-d H');
    if (!isset($v['horas'])) $v['horas'] = array();
    $v['horas'][$hh] = (isset($v['horas'][$hh]) ? (int) $v['horas'][$hh] : 0) + 1;
    $v['horas'] = array_slice($v['horas'], -120, null, true);
    if (!isset($v['fontes'][$m])) $v['fontes'][$m] = array();
    $v['fontes'][$m][$fonte] = (isset($v['fontes'][$m][$fonte]) ? (int) $v['fontes'][$m][$fonte] : 0) + 1;
    $v['fontes'] = array_slice($v['fontes'], -13, null, true);
    if ($termo !== '') {  // palavra real vinda do link do anuncio (utm_term / {keyword})
        if (!isset($v['termos'][$m])) $v['termos'][$m] = array();
        $v['termos'][$m][$termo] = (isset($v['termos'][$m][$termo]) ? (int) $v['termos'][$m][$termo] : 0) + 1;
        if (count($v['termos'][$m]) > 150) { arsort($v['termos'][$m]); $v['termos'][$m] = array_slice($v['termos'][$m], 0, 100, true); }
        $v['termos'] = array_slice($v['termos'], -13, null, true);
    }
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
// ao atualizar o plugin, limpa o cache de paginas para que as paginas guardadas ganhem o codigo novo (ex.: pessoas online agora)
add_action('init', function () {
    if (get_option('bap_ver_purge') === BAP_VERSION) return;
    update_option('bap_ver_purge', BAP_VERSION, false);
    foreach (array('wp_cache_flush', 'rocket_clean_domain', 'w3tc_flush_all', 'wp_cache_clear_cache', 'sg_cachepress_purge_cache', 'autoptimizeCache::clearall', 'breeze_cache_flush', 'hummingbird_clear_cache') as $f) {
        if (strpos($f, '::') !== false) { list($c, $m) = explode('::', $f); if (class_exists($c) && is_callable(array($c, $m))) { try { call_user_func(array($c, $m)); } catch (Throwable $e) {} } }
        elseif (function_exists($f)) { try { call_user_func($f); } catch (Throwable $e) {} }
    }
    do_action('litespeed_purge_all'); do_action('wpfc_clear_all_cache'); do_action('cachify_flush_cache'); do_action('swcfpc_purge_cache');
}, 99);
if (!function_exists('bap_sem_cache')) {
function bap_sem_cache() {  // resposta ao vivo: nunca pode ser guardada por cache de servidor, CDN ou navegador
    if (!defined('DONOTCACHEPAGE')) define('DONOTCACHEPAGE', true);
    if (function_exists('nocache_headers')) nocache_headers();
    if (!headers_sent()) { header('Cache-Control: no-store, no-cache, must-revalidate, max-age=0'); header('X-LiteSpeed-Cache-Control: no-cache'); header('Pragma: no-cache'); }
}
}
if (!function_exists('bap_online_ping')) {
function bap_online_ping($r) {
    $ua = isset($_SERVER['HTTP_USER_AGENT']) ? strtolower((string) $_SERVER['HTTP_USER_AGENT']) : '';
    if ($ua === '' || preg_match('/bot|crawl|spider|slurp|preview|headless|lighthouse|pingdom|uptime|monitor|curl|wget|python|facebookexternalhit/', $ua)) return array('ok' => true);
    $id = substr(preg_replace('/[^a-z0-9]/', '', strtolower((string) $r->get_param('i'))), 0, 16);
    if ($id === '') return array('ok' => true);
    $path = substr((string) parse_url(esc_url_raw((string) $r->get_param('p')), PHP_URL_PATH), 0, 120);
    $o = get_transient('bap_online'); if (!is_array($o)) $o = array();
    $t = time(); foreach ($o as $k => $x) { if ($t - (int) $x[0] > 120) unset($o[$k]); }
    if (count($o) < 500 || isset($o[$id])) $o[$id] = array($t, $path);
    set_transient('bap_online', $o, 300);
    return array('ok' => true);
}
}
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/agora-n', array('methods' => 'GET', 'permission_callback' => '__return_true', 'callback' => function () {
        bap_sem_cache();
        $o = get_transient('bap_online'); $n = 0; $t = time();
        if (is_array($o)) foreach ($o as $x) { if ($t - (int) $x[0] <= 120) $n++; }
        return array('agora' => $n);
    }));
    register_rest_route('autopilot/v1', '/agora', array('methods' => 'POST', 'permission_callback' => '__return_true', 'callback' => 'bap_online_ping'));
    register_rest_route('autopilot/v1', '/visita', array('methods' => 'POST', 'permission_callback' => '__return_true', 'callback' => 'bap_visita_registrar'));
    register_rest_route('autopilot/v1', '/visitas', array('methods' => 'GET', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function () { return get_option('bap_visitas', array()); }));
});
add_action('wp_footer', function () {
    if (is_admin() || is_user_logged_in() || is_preview()) return;
    echo '<script id="bap-visita">(function(){try{if(navigator.webdriver)return;var u=' . wp_json_encode(esc_url_raw(rest_url('autopilot/v1/visita'))) . ';'
       . 'var q=new URLSearchParams(location.search),d=JSON.stringify({p:location.pathname,r:document.referrer||"",t:q.get("utm_term")||q.get("keyword")||q.get("termo")||""});'
       . 'if(!(navigator.sendBeacon&&navigator.sendBeacon(u,new Blob([d],{type:"application/json"}))))fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:d,keepalive:true});'
       . 'var a=' . wp_json_encode(esc_url_raw(rest_url('autopilot/v1/agora'))) . ',i=Math.random().toString(36).slice(2,12);function pg(){if(document.hidden)return;var b=JSON.stringify({i:i,p:location.pathname});try{if(!(navigator.sendBeacon&&navigator.sendBeacon(a,new Blob([b],{type:"application/json"}))))fetch(a,{method:"POST",headers:{"Content-Type":"application/json"},body:b,keepalive:true})}catch(e){}}pg();setInterval(pg,30000);document.addEventListener("visibilitychange",pg)}catch(e){}})();</script>';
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


// 9b) Aviso de cookies com consentimento (UE/UK/CH): analitica so depois de aceitar; aceitar e recusar com o mesmo destaque.
function bap_cookie_ativo() {
    $o = get_option('bap_cookie_banner', 'auto');
    if ($o === '0' || $o === 0 || $o === 'off') return false;
    if ($o === '1' || $o === 'on') return true;
    $l = strtolower(substr((string) get_locale(), 0, 5));
    return in_array($l, array('de_de','de_at','de_ch','fr_fr','fr_be','fr_ch','es_es','pl_pl','it_it','nl_nl','nl_be','pt_pt','en_gb','en_ie','sv_se','da_dk','fi','cs_cz','sk_sk','bg_bg','hr','ro_ro','hu_hu','nb_no'), true) || in_array(substr($l, 0, 2), array('fi','hr'), true);
}
function bap_cookie_textos() {
    $t = array(
        'de' => array('Wir nutzen Cookies für Statistiken und Werbung. Sie entscheiden, was erlaubt ist.', 'Akzeptieren', 'Ablehnen', 'Mehr erfahren'),
        'fr' => array('Nous utilisons des cookies pour les statistiques et la publicité. Vous choisissez ce qui est autorisé.', 'Accepter', 'Refuser', 'En savoir plus'),
        'es' => array('Usamos cookies para estadísticas y publicidad. Tú decides qué se permite.', 'Aceptar', 'Rechazar', 'Más información'),
        'pl' => array('Używamy plików cookies do statystyk i reklam. Ty decydujesz, na co się zgadzasz.', 'Akceptuję', 'Odrzucam', 'Dowiedz się więcej'),
        'it' => array('Usiamo i cookie per statistiche e pubblicità. Sei tu a decidere cosa consentire.', 'Accetta', 'Rifiuta', 'Scopri di più'),
        'pt' => array('Usamos cookies para estatísticas e publicidade. Você decide o que permitir.', 'Aceitar', 'Recusar', 'Saiba mais'),
        'en' => array('We use cookies for statistics and advertising. You decide what is allowed.', 'Accept', 'Reject', 'Learn more'),
    );
    $k = substr((string) get_locale(), 0, 2);
    return isset($t[$k]) ? $t[$k] : $t['en'];
}
add_action('wp_head', function () {
    if (is_admin() || !bap_cookie_ativo()) return;
    echo '<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments)}'
       . 'var bapC=null;try{bapC=localStorage.getItem("bap_consent")}catch(e){}'
       . 'gtag("consent","default",{ad_storage:bapC==="1"?"granted":"denied",ad_user_data:bapC==="1"?"granted":"denied",ad_personalization:bapC==="1"?"granted":"denied",analytics_storage:bapC==="1"?"granted":"denied",wait_for_update:500});</script>';
}, 0);
add_action('wp_footer', function () {
    if (is_admin() || is_user_logged_in() || !bap_cookie_ativo()) return;
    $t = bap_cookie_textos();
    $url = get_transient('bap_cookie_url');
    if ($url === false) {
        $q = new WP_Query(array('post_type' => 'page', 'post_status' => 'publish', 's' => 'cookie', 'posts_per_page' => 1, 'no_found_rows' => true));
        $url = $q->have_posts() ? get_permalink($q->posts[0]->ID) : '';
        set_transient('bap_cookie_url', $url, DAY_IN_SECONDS);
    }
    $mais = $url ? ' <a href="' . esc_url($url) . '" style="color:#fff;text-decoration:underline">' . esc_html($t[3]) . '</a>' : '';
    echo '<div id="bap-ck" role="dialog" aria-label="Cookies" style="display:none;position:fixed;left:12px;right:12px;bottom:12px;z-index:99999;max-width:560px;margin:0 auto;background:#111827;color:#fff;border-radius:12px;padding:12px 14px;box-shadow:0 10px 40px rgba(0,0,0,.35);font:14px/1.45 system-ui,sans-serif">'
       . '<div style="margin-bottom:12px">' . esc_html($t[0]) . $mais . '</div><div style="display:flex;gap:10px;flex-wrap:wrap">'
       . '<button type="button" data-c="1" style="flex:1;min-width:120px;padding:9px 14px;border-radius:8px;border:0;background:#fff;color:#111827;font-weight:700;cursor:pointer">' . esc_html($t[1]) . '</button>'
       . '<button type="button" data-c="0" style="flex:1;min-width:120px;padding:9px 14px;border-radius:8px;border:0;background:#fff;color:#111827;font-weight:700;cursor:pointer">' . esc_html($t[2]) . '</button></div></div>'
       . '<script>(function(){var b=document.getElementById("bap-ck");if(!b)return;var v=null;try{v=localStorage.getItem("bap_consent")}catch(e){}if(v===null)b.style.display="block";'
       . 'b.addEventListener("click",function(e){var c=e.target.getAttribute&&e.target.getAttribute("data-c");if(c===null||c===undefined)return;try{localStorage.setItem("bap_consent",c)}catch(x){}'
       . 'var g=c==="1"?"granted":"denied";if(window.gtag)gtag("consent","update",{ad_storage:g,ad_user_data:g,ad_personalization:g,analytics_storage:g});b.style.display="none"});'
       . 'window.bapCookies=function(){try{localStorage.removeItem("bap_consent")}catch(e){}b.style.display="block"}})();</script>';
}, 99);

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

// 9d) Qual botao de compra recebe mais clique: topo, meio, final, barra fixa do celular ou abaixo do video (eventos cta_* no GA4)
add_action('wp_footer', function () {
    if (is_admin() || is_user_logged_in() || !is_singular('post')) return;
    if (!preg_match('/^G-[A-Z0-9]{4,16}$/', (string) get_option('bap_ga4', ''))) return;
    echo '<script>document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest("a");if(!a||typeof gtag!=="function")return;var n="";'
       . 'if(a.closest(".bap-sticky"))n="cta_sticky";else if(a.closest(".bap-video-cta"))n="cta_video";else if(a.classList.contains("bap-btn")){var b=[].slice.call(document.querySelectorAll("a.bap-btn")),i=b.indexOf(a);n=i===0?"cta_topo":(i===b.length-1?"cta_final":"cta_meio")}'
       . 'if(n)try{gtag("event",n,{pagina:location.pathname})}catch(x){}},true)</script>';
}, 99);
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
            foreach (array('cache_estatico', 'defer_js', 'sem_gravatar', 'sem_emoji', 'sem_embeds') as $k) {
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

// extras de velocidade (ligados pelo painel): sem script de emoji e sem script de embeds do WordPress
add_action('init', function () {
    if (is_admin() || !function_exists('bap_vel')) return;
    if (bap_vel('sem_emoji')) {
        remove_action('wp_head', 'print_emoji_detection_script', 7);
        remove_action('wp_print_styles', 'print_emoji_styles');
    }
}, 20);
add_action('wp_footer', function () {
    if (!is_admin() && function_exists('bap_vel') && bap_vel('sem_embeds')) wp_dequeue_script('wp-embed');
}, 1);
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

function bap_seo_on() { return (bool) get_option('bap_seo_proprio'); }
function bap_serp_tem_plugin_seo() {
    if (bap_seo_on()) return false;
    return defined('RANK_MATH_VERSION') || defined('WPSEO_VERSION') || defined('AIOSEO_VERSION') || class_exists('RankMath');
}

// sem plugin de SEO, o titulo da aba/Google dos posts usa o titulo SEO (ate 60 caracteres) enviado pelo sistema
add_filter('pre_get_document_title', function ($t) {
    if (is_singular() && !bap_serp_tem_plugin_seo()) {
        $m = get_post_meta(get_queried_object_id(), 'rank_math_title', true);
        if ($m) return wp_strip_all_tags($m);
    }
    return $t;
}, 19);

add_filter('pre_get_document_title', function ($t) {
    $s = get_option('bap_serp');
    if (is_array($s) && !empty($s['titulo']) && is_front_page() && !bap_serp_tem_plugin_seo()) return $s['titulo'];
    return $t;
}, 20);

// titulo de paginas/categorias/tags curto demais (Bing: "page titles too short"): completa com o assunto do site, ate ~60 caracteres
add_filter('document_title', function ($t) {
    if (is_front_page() || is_404() || is_search() || bap_serp_tem_plugin_seo()) return $t;
    $t = (string) $t;
    if (mb_strlen($t) >= 40) return $t;
    $s = get_option('bap_serp');
    $extra = (is_array($s) && !empty($s['titulo'])) ? (string) $s['titulo'] : (string) get_bloginfo('description');
    $extra = trim(wp_strip_all_tags($extra));
    if ($extra === '' || mb_stripos($t, $extra) !== false) return $t;
    $room = 60 - mb_strlen($t) - 3;
    if ($room < 12) return $t;
    if (mb_strlen($extra) > $room) { $extra = mb_substr($extra, 0, $room); $sp = mb_strrpos($extra, ' '); if ($sp !== false && $sp > 8) $extra = mb_substr($extra, 0, $sp); $extra = rtrim($extra, " -|,:;"); }
    return $extra === '' ? $t : $t . ' | ' . $extra;
}, 30);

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
    if (is_singular('post') && !is_front_page()) {  // data de publicacao/atualizacao: o Google mostra a data no resultado
        $pp = get_queried_object();
        echo '<meta property="article:published_time" content="' . esc_attr(get_the_date('c', $pp)) . '">' . "\n";
        echo '<meta property="article:modified_time" content="' . esc_attr(get_the_modified_date('c', $pp)) . '">' . "\n";
        echo '<meta property="og:updated_time" content="' . esc_attr(get_the_modified_date('c', $pp)) . '">' . "\n";
    }
    if ($img) {
        echo '<meta property="og:image" content="' . esc_url($img) . '">' . "\n";
        if (is_singular() && has_post_thumbnail(get_queried_object())) {
            $im = wp_get_attachment_image_src(get_post_thumbnail_id(get_queried_object()), 'full');
            if ($im) {
                echo '<meta property="og:image:width" content="' . (int) $im[1] . '">' . "\n";
                echo '<meta property="og:image:height" content="' . (int) $im[2] . '">' . "\n";
            }
            echo '<meta property="og:image:alt" content="' . esc_attr(wp_strip_all_tags(get_the_title(get_queried_object()))) . '">' . "\n";
        }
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
// 14. Imagem destacada nos resultados do Google: o schema Article de cada post passa a listar a imagem em 3 formatos
//     (16:9, 4:3 e 1:1, exigido pelo Google para miniatura/Discover) e usa as datas reais de publicacao e atualizacao.
// ---------------------------------------------------------------------------------------------
function bap_img_crops($aid) {
    $m = get_post_meta($aid, '_bap_crops', true);
    if (is_array($m) && !empty($m['1x1'])) return $m;
    $file = get_attached_file($aid);
    if (!$file || !file_exists($file)) return array();
    $up = wp_get_upload_dir();
    $out = array();
    foreach (array('1x1' => array(1, 1), '4x3' => array(4, 3)) as $k => $r) {
        $ed = wp_get_image_editor($file);
        if (is_wp_error($ed)) continue;
        $sz = $ed->get_size();
        $w = (int) $sz['width']; $h = (int) $sz['height'];
        $cw = min($w, (int) floor($h * $r[0] / $r[1]));
        $ch = (int) floor($cw * $r[1] / $r[0]);
        if ($cw < 400 || $ch < 300) continue;
        $ed->crop((int) (($w - $cw) / 2), (int) (($h - $ch) / 2), $cw, $ch);
        $i = pathinfo($file);
        $res = $ed->save($i['dirname'] . '/' . $i['filename'] . '-bap' . $k . '.' . $i['extension']);
        if (is_wp_error($res) || empty($res['path'])) continue;
        $out[$k] = str_replace($up['basedir'], $up['baseurl'], $res['path']);
    }
    if ($out) update_post_meta($aid, '_bap_crops', $out);
    return $out;
}
add_filter('the_content', function ($c) {
    if (!is_singular('post') || !in_the_loop() || !is_main_query() || strpos($c, 'application/ld+json') === false) return $c;
    $aid = get_post_thumbnail_id();
    if (!$aid) return $c;
    $full = wp_get_attachment_image_url($aid, 'full');
    if (!$full) return $c;
    $crops = bap_img_crops($aid);
    $imgs = array($full);
    foreach (array('4x3', '1x1') as $k) if (!empty($crops[$k])) $imgs[] = $crops[$k];
    return preg_replace_callback('#<script type="application/ld\+json">(.*?)</script>#s', function ($m) use ($imgs) {
        $j = json_decode(html_entity_decode($m[1], ENT_QUOTES), true);
        if (!is_array($j)) $j = json_decode($m[1], true);
        if (!is_array($j)) return $m[0];
        $t = $j['@type'] ?? '';
        $t = is_array($t) ? $t : array($t);
        if (!in_array('Article', $t, true) && !in_array('BlogPosting', $t, true)) return $m[0];
        $j['image'] = $imgs;
        $j['datePublished'] = get_the_date('c');
        $j['dateModified'] = get_the_modified_date('c');
        return '<script type="application/ld+json">' . wp_json_encode($j, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES) . '</script>';
    }, $c);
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
    if (get_option('bap_crm_v') !== '4') {
        require_once ABSPATH . 'wp-admin/includes/upgrade.php';
        $t = bap_crm_tabela(); $cs = $wpdb->get_charset_collate();
        dbDelta("CREATE TABLE $t (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, criado DATETIME NOT NULL, atualizado DATETIME NOT NULL,
            nome VARCHAR(120) NOT NULL DEFAULT '', telefone VARCHAR(40) NOT NULL DEFAULT '', canal VARCHAR(20) NOT NULL DEFAULT 'manual',
            etapa VARCHAR(20) NOT NULL DEFAULT 'novo', origem VARCHAR(40) NOT NULL DEFAULT '', meio VARCHAR(40) NOT NULL DEFAULT '',
            pagina VARCHAR(255) NOT NULL DEFAULT '', pagina_entrada VARCHAR(255) NOT NULL DEFAULT '', local VARCHAR(20) NOT NULL DEFAULT '',
            valor DECIMAL(12,2) NOT NULL DEFAULT 0, notas TEXT NULL, fechado_em DATETIME NULL, cid VARCHAR(40) NOT NULL DEFAULT '',
            email VARCHAR(120) NOT NULL DEFAULT '', servico VARCHAR(120) NOT NULL DEFAULT '', tags VARCHAR(255) NOT NULL DEFAULT '',
            prioridade VARCHAR(10) NOT NULL DEFAULT 'normal', proximo DATE NULL, motivo VARCHAR(120) NOT NULL DEFAULT '', etapa_ant VARCHAR(20) NOT NULL DEFAULT '',
            PRIMARY KEY  (id), KEY etapa (etapa), KEY criado (criado)) $cs;");
        dbDelta("CREATE TABLE {$wpdb->prefix}bap_crm_log (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, lead_id BIGINT UNSIGNED NOT NULL, criado DATETIME NOT NULL,
            tipo VARCHAR(12) NOT NULL DEFAULT 'nota', texto VARCHAR(500) NOT NULL DEFAULT '',
            PRIMARY KEY  (id), KEY lead_id (lead_id)) $cs;");
        update_option('bap_crm_v', '4', false);
    }
    add_rewrite_tag('%bap_crm%', '([^&]+)');
    add_rewrite_rule('^crm/?$', 'index.php?bap_crm=1', 'top');
    add_rewrite_rule('^stats/?$', 'index.php?bap_crm=stats', 'top');
    add_rewrite_rule('^crm/admin/?$', 'index.php?bap_crm=admin', 'top');
    // garante /stats e /crm: refaz as regras sempre que alguma sumir (outro plugin ou o tema podem sobrescrever)
    $bap_rr = get_option('rewrite_rules');
    if (get_option('bap_crm_rw') !== '4' || (is_array($bap_rr) && !isset($bap_rr['^stats/?$']))) { flush_rewrite_rules(false); update_option('bap_crm_rw', '4', false); }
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
        global $wpdb; $t = bap_crm_tabela(); $w = bap_crm_papel() === 'admin' ? '' : "WHERE etapa<>'lixeira'";
        return array('leads' => $wpdb->get_results("SELECT * FROM $t $w ORDER BY id DESC LIMIT 3000", ARRAY_A), 'agora' => current_time('mysql'));
    }));
    register_rest_route('autopilot/v1', '/crm', array('methods' => 'POST', 'permission_callback' => $adm, 'callback' => function ($r) {
        global $wpdb; $t = bap_crm_tabela(); $d = $r->get_json_params(); $id = (int) ($d['id'] ?? 0);
        $etapas = array('clique', 'novo', 'contatado', 'orcamento', 'agendado', 'fechado', 'perdido');
        $novo = false; $antes = $id ? $wpdb->get_row($wpdb->prepare("SELECT etapa, valor FROM $t WHERE id=%d", $id), ARRAY_A) : null;
        if ($id && (!$antes || $antes['etapa'] === 'lixeira')) return bap_crm_nao('Contato não encontrado.');
        $troca = isset($d['etapa']) && in_array($d['etapa'], $etapas, true) && $antes && $antes['etapa'] !== $d['etapa'];
        if (!$id && !bap_crm_pode('criar')) return bap_crm_nao();
        if ($id) {
            $edita = false; foreach (array('nome', 'telefone', 'email', 'servico', 'notas', 'tags', 'prioridade', 'proximo', 'origem', 'motivo') as $k) if (isset($d[$k])) $edita = true;
            if ($edita && !bap_crm_pode('editar') && !(isset($d['etapa']) && count($d) <= 3)) return bap_crm_nao();
            if ($troca && !bap_crm_pode('mover')) return bap_crm_nao();
            if ($troca && $d['etapa'] === 'fechado' && !bap_crm_pode('fechar')) return bap_crm_nao();
            if ($antes['etapa'] === 'fechado' && !bap_crm_pode('reabrir') && ($troca || (isset($d['valor']) && (float) $d['valor'] !== (float) $antes['valor']))) return bap_crm_nao('Vendas já fechadas só podem ser alteradas pelo responsável pelo sistema.');
        }
        if (!$id) { $d['canal'] = sanitize_key($d['canal'] ?? 'manual'); $d['origem'] = array('f' => sanitize_key($d['origem_txt'] ?? ($d['origem'] ?? 'manual')), 'm' => ''); $d['etapa'] = in_array($d['etapa'] ?? '', $etapas, true) ? $d['etapa'] : 'novo'; $id = bap_crm_novo($d); $novo = true; bap_crm_log($id, 'sistema', 'Contato criado manualmente'); bap_crm_audit('criou contato', '#' . $id); }
        $upd = array('atualizado' => current_time('mysql'));
        foreach (array('nome' => 120, 'telefone' => 40, 'email' => 120, 'servico' => 120, 'motivo' => 120) as $k => $n) if (isset($d[$k])) $upd[$k] = mb_substr(sanitize_text_field($d[$k]), 0, $n);
        if (isset($d['notas'])) $upd['notas'] = sanitize_textarea_field($d['notas']);
        if (isset($d['origem']) && is_string($d['origem'])) $upd['origem'] = sanitize_key($d['origem']);
        if (isset($d['canal']) && is_string($d['canal']) && !$novo) $upd['canal'] = sanitize_key($d['canal']);
        if (isset($d['valor'])) $upd['valor'] = (float) $d['valor'];
        if (isset($d['prioridade']) && in_array($d['prioridade'], array('alta', 'normal', 'baixa'), true)) $upd['prioridade'] = $d['prioridade'];
        if (isset($d['proximo'])) $upd['proximo'] = preg_match('/^\d{4}-\d{2}-\d{2}$/', (string) $d['proximo']) ? $d['proximo'] : null;
        if (isset($d['tags'])) { $tg = array(); foreach (explode(',', (string) $d['tags']) as $x) { $x = trim(sanitize_text_field($x)); if ($x !== '' && !in_array($x, $tg, true)) $tg[] = mb_substr($x, 0, 30); } $upd['tags'] = mb_substr(implode(',', array_slice($tg, 0, 10)), 0, 255); }
        $antes = $wpdb->get_row($wpdb->prepare("SELECT etapa, valor FROM $t WHERE id=%d", $id), ARRAY_A);
        if (isset($d['etapa']) && in_array($d['etapa'], $etapas, true)) {
            $upd['etapa'] = $d['etapa'];
            if ($d['etapa'] !== 'fechado') $upd['fechado_em'] = null; elseif (!$antes || $antes['etapa'] !== 'fechado') $upd['fechado_em'] = current_time('mysql');
            if ($antes && $antes['etapa'] !== $d['etapa']) { bap_crm_log($id, 'etapa', 'Moveu para ' . $d['etapa'] . (!empty($d['motivo']) && $d['etapa'] === 'perdido' ? ' (' . sanitize_text_field($d['motivo']) . ')' : '')); bap_crm_audit('moveu #' . $id, $antes['etapa'] . ' → ' . $d['etapa'] . (isset($upd['valor']) && $d['etapa'] === 'fechado' ? ' · R$ ' . $upd['valor'] : '')); }
        }
        if (!$novo && !$troca && count($upd) > 1) bap_crm_audit('editou #' . $id, implode(', ', array_diff(array_keys($upd), array('atualizado'))));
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
        global $wpdb; $t = bap_crm_tabela(); $id = (int) $r->get_param('id'); $adm_ = bap_crm_papel() === 'admin';
        $row = $wpdb->get_row($wpdb->prepare("SELECT id, nome, etapa FROM $t WHERE id=%d", $id), ARRAY_A); if (!$row) return array('ok' => true);
        if ($r->get_param('definitivo')) {
            if (!$adm_) return bap_crm_nao();
            $wpdb->delete($t, array('id' => $id)); $wpdb->delete($wpdb->prefix . 'bap_crm_log', array('lead_id' => $id)); bap_crm_audit('apagou definitivamente #' . $id, $row['nome']); return array('ok' => true);
        }
        if (!bap_crm_pode('apagar')) return bap_crm_nao();
        if ($row['etapa'] !== 'lixeira') { $wpdb->update($t, array('etapa_ant' => $row['etapa'], 'etapa' => 'lixeira', 'atualizado' => current_time('mysql')), array('id' => $id)); bap_crm_log($id, 'sistema', 'Movido para a lixeira por ' . bap_crm_quem()); bap_crm_audit('moveu para a lixeira #' . $id, $row['nome'] . ' (' . $row['etapa'] . ')'); }
        return array('ok' => true);
    }));
    register_rest_route('autopilot/v1', '/crm-restaurar', array('methods' => 'POST', 'permission_callback' => function () { return bap_crm_papel() === 'admin'; }, 'callback' => function ($r) {
        global $wpdb; $t = bap_crm_tabela(); $id = (int) $r->get_param('id'); $row = $wpdb->get_row($wpdb->prepare("SELECT etapa_ant, nome FROM $t WHERE id=%d AND etapa='lixeira'", $id), ARRAY_A);
        if ($row) { $wpdb->update($t, array('etapa' => $row['etapa_ant'] ?: 'novo', 'atualizado' => current_time('mysql')), array('id' => $id)); bap_crm_audit('restaurou #' . $id, $row['nome']); }
        return array('ok' => true);
    }));
    register_rest_route('autopilot/v1', '/crm-admin', array('methods' => 'GET', 'permission_callback' => function () { return bap_crm_papel() === 'admin'; }, 'callback' => function () {
        global $wpdb; $t = bap_crm_tabela(); $a = bap_crm_auth(); $ad = get_option('bap_crm_admin');
        return array('perm' => bap_crm_perm(), 'cliente' => $a['u'] ?? '', 'admin' => is_array($ad) ? ($ad['u'] ?? '') : '', 'cfg' => (array) get_option('bap_stats_cfg', array()), 'versao' => defined('BAP_VERSION') ? BAP_VERSION : '',
                     'mp' => (bool) get_option('bap_ga4_secret', ''), 'agora' => current_time('mysql'), 'audit' => array_slice(array_reverse((array) get_option('bap_crm_audit', array())), 0, 300),
                     'lixeira' => $wpdb->get_results("SELECT id,nome,telefone,etapa_ant,valor,atualizado FROM $t WHERE etapa='lixeira' ORDER BY atualizado DESC LIMIT 300", ARRAY_A),
                     'total' => (int) $wpdb->get_var("SELECT COUNT(*) FROM $t WHERE etapa<>'lixeira'"));
    }));
    register_rest_route('autopilot/v1', '/crm-admin', array('methods' => 'POST', 'permission_callback' => function () { return bap_crm_papel() === 'admin'; }, 'callback' => function ($r) {
        global $wpdb; $t = bap_crm_tabela(); $d = $r->get_json_params(); $msg = array(); $reemitir = null; $atual = bap_crm_sessao();
        if (isset($d['perm']) && is_array($d['perm'])) { $p = bap_crm_perm(); $mud = array(); foreach (bap_crm_perm_padrao() as $k => $v) if (isset($d['perm'][$k]) && (bool) $d['perm'][$k] !== $p[$k]) { $p[$k] = (bool) $d['perm'][$k]; $mud[] = $k . '=' . ($p[$k] ? 'sim' : 'nao'); } update_option('bap_crm_perm', $p, false); if ($mud) bap_crm_audit('permissoes do cliente', implode(', ', $mud)); $msg[] = 'Permissões salvas.'; }
        $ad = get_option('bap_crm_admin'); $cl = bap_crm_auth();
        if (!empty($d['cliente_usuario']) || !empty($d['cliente_senha'])) {
            $u = sanitize_text_field((string) ($d['cliente_usuario'] ?? ($cl['u'] ?? ''))); $pw = (string) ($d['cliente_senha'] ?? '');
            if ($u === '' || strcasecmp($u, (string) ($ad['u'] ?? '')) === 0) return bap_crm_nao('Usuário inválido ou igual ao do administrador.');
            if ($pw !== '' && mb_strlen($pw) < 6) return bap_crm_nao('A senha do cliente precisa ter ao menos 6 caracteres.');
            update_option('bap_crm_auth', array('u' => $u, 'h' => $pw !== '' ? wp_hash_password($pw) : ($cl['h'] ?? '')), false); bap_crm_audit('acesso do cliente', 'usuario ' . $u . ($pw !== '' ? ' + nova senha' : '')); $msg[] = 'Acesso do cliente atualizado.';
        }
        if (!empty($d['admin_senha'])) {
            if (mb_strlen((string) $d['admin_senha']) < 8) return bap_crm_nao('A senha do administrador precisa ter ao menos 8 caracteres.');
            $ad = is_array($ad) ? $ad : array('u' => 'admin'); $ad['h'] = wp_hash_password((string) $d['admin_senha']); update_option('bap_crm_admin', $ad, false); bap_crm_audit('senha do admin alterada'); $msg[] = 'Senha do administrador alterada.'; $reemitir = $ad; $reemitir['papel'] = 'admin';
        }
        if (isset($d['cfg']) && is_array($d['cfg'])) { $c = (array) get_option('bap_stats_cfg', array()); foreach (array('mensalidade', 'ticket', 'cpc_padrao', 'margem', 'gestor') as $k) if (isset($d['cfg'][$k])) $c[$k] = max(0, min(1000000, (float) $d['cfg'][$k])); if (isset($d['cfg']['inicio'])) { $i = (string) $d['cfg']['inicio']; $c['inicio'] = preg_match('/^\d{4}-\d{2}-\d{2}$/', $i) ? $i : ''; }
 update_option('bap_stats_cfg', $c, false); bap_crm_audit('valores (admin)', wp_json_encode(array_intersect_key($c, array_flip(array('mensalidade', 'ticket', 'cpc_padrao', 'inicio', 'gestor'))))); $msg[] = 'Valores salvos.'; }
        $acao = (string) ($d['acao'] ?? '');
        if ($acao === 'sair_todos') { update_option('bap_crm_salt', wp_generate_password(20, false), false); bap_crm_audit('encerrou todas as sessoes'); $msg[] = 'Todas as sessões foram encerradas (o cliente precisará entrar de novo).'; $reemitir = array('u' => $atual['u'] ?? '', 'papel' => 'x'); }
        if ($acao === 'limpar_audit') { update_option('bap_crm_audit', array(), false); bap_crm_audit('limpou o registro'); $msg[] = 'Registro limpo.'; }
        if ($acao === 'esvaziar_lixeira') { $ids = $wpdb->get_col("SELECT id FROM $t WHERE etapa='lixeira'"); foreach ($ids as $i) { $wpdb->delete($t, array('id' => (int) $i)); $wpdb->delete($wpdb->prefix . 'bap_crm_log', array('lead_id' => (int) $i)); } bap_crm_audit('esvaziou a lixeira', count($ids) . ' contatos'); $msg[] = 'Lixeira esvaziada.'; }
        if ($reemitir && $atual) { foreach (bap_crm_contas() as $x) if ($x['u'] === $atual['u']) bap_crm_cookie_emitir($x); }
        return array('ok' => true, 'msg' => implode(' ', $msg));
    }));
});
// formulario de orcamento do site -> entra como lead identificado
add_action('bap_lead_recebido', function ($d) { bap_crm_novo(array('nome' => $d['nome'] ?? '', 'telefone' => $d['telefone'] ?? '', 'canal' => 'formulario', 'etapa' => 'novo',
    'pagina' => $d['pagina'] ?? '', 'origem' => $d['origem'] ?? array(), 'notas' => $d['mensagem'] ?? '', 'cid' => $d['cid'] ?? '')); });
add_filter('query_vars', function ($v) { $v[] = 'bap_crm'; return $v; });
// /stats, /crm e /crm/admin funcionam mesmo com links simples (sem regra de reescrita) ou regra apagada por outro plugin
add_filter('request', function ($qv) {
    $path = trim((string) parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH), '/');
    $base = trim((string) parse_url(home_url('/'), PHP_URL_PATH), '/');
    if ($base !== '' && strpos($path, $base) === 0) $path = trim(substr($path, strlen($base)), '/');
    $mapa = array('stats' => 'stats', 'crm' => '1', 'crm/admin' => 'admin');
    if (isset($mapa[$path])) return array('bap_crm' => $mapa[$path]);
    return $qv;
});
function bap_crm_auth() { $a = get_option('bap_crm_auth'); return is_array($a) && !empty($a['u']) && !empty($a['h']) ? $a : null; }
function bap_crm_contas() {
    $o = array(); $ad = get_option('bap_crm_admin');
    if (is_array($ad) && !empty($ad['u']) && !empty($ad['h'])) { $ad['papel'] = 'admin'; $o[] = $ad; }
    $a = bap_crm_auth(); if ($a) { $a['papel'] = 'cliente'; $o[] = $a; }
    return $o;
}
function bap_crm_token($a, $exp) { return hash_hmac('sha256', $a['u'] . '|' . $exp . '|' . substr($a['h'], -16) . '|' . get_option('bap_crm_salt', ''), wp_salt('auth')); }
function bap_crm_sessao() {
    if (empty($_COOKIE['bap_crm_s'])) return null;
    $p = explode('|', (string) $_COOKIE['bap_crm_s']);
    if (count($p) !== 3 || (int) $p[1] < time()) return null;
    foreach (bap_crm_contas() as $c) if (hash_equals($c['u'], $p[0]) && hash_equals(bap_crm_token($c, (int) $p[1]), $p[2])) return $c;
    return null;
}
function bap_crm_cookie_emitir($c) {
    $exp = time() + 30 * DAY_IN_SECONDS;
    setcookie('bap_crm_s', $c['u'] . '|' . $exp . '|' . bap_crm_token($c, $exp), array('expires' => $exp, 'path' => '/', 'secure' => is_ssl(), 'httponly' => true, 'samesite' => 'Strict'));
}
function bap_crm_cookie_ok() { return (bool) bap_crm_sessao(); }
function bap_crm_papel() {
    if (current_user_can('manage_options')) return 'admin';
    $s = bap_crm_sessao(); return $s ? $s['papel'] : '';
}
function bap_crm_perm_padrao() { return array('acesso' => true, 'stats' => true, 'criar' => true, 'editar' => true, 'mover' => true, 'fechar' => true, 'reabrir' => false, 'apagar' => false, 'exportar' => true, 'valores' => true); }
function bap_crm_perm() { $p = get_option('bap_crm_perm', array()); $d = bap_crm_perm_padrao(); if (is_array($p)) foreach ($d as $k => $v) if (isset($p[$k])) $d[$k] = (bool) $p[$k]; return $d; }
function bap_crm_pode($k) { if (bap_crm_papel() === 'admin') return true; $p = bap_crm_perm(); return !empty($p[$k]); }
function bap_crm_autorizado() { $p = bap_crm_papel(); return $p === 'admin' || ($p === 'cliente' && bap_crm_pode('acesso')); }
function bap_crm_nao($m = 'Sem permissão para esta ação. Fale com o responsável pelo sistema.') { return new WP_Error('bap_nao', $m, array('status' => 403)); }
function bap_crm_quem() { $s = bap_crm_sessao(); if ($s) return $s['u']; $u = wp_get_current_user(); return $u && $u->exists() ? 'wp:' . $u->user_login : '-'; }
function bap_crm_audit($acao, $det = '') {
    $l = get_option('bap_crm_audit', array()); if (!is_array($l)) $l = array();
    $ip = isset($_SERVER['REMOTE_ADDR']) ? preg_replace('/(\d+)$/', 'x', preg_replace('/[^0-9a-f.:]/i', '', (string) $_SERVER['REMOTE_ADDR'])) : '';
    $l[] = array('t' => current_time('mysql'), 'u' => bap_crm_quem(), 'p' => bap_crm_papel(), 'a' => $acao, 'd' => mb_substr((string) $det, 0, 240), 'ip' => $ip);
    if (count($l) > 500) $l = array_slice($l, -500);
    update_option('bap_crm_audit', $l, false);
}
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
    $rota = $q === 'stats' ? 'stats' : ($q === 'admin' ? 'crm/admin' : 'crm'); $dest = home_url('/' . $rota . '/');
    if (isset($_GET['sair'])) { bap_crm_audit('saiu'); setcookie('bap_crm_s', '', array('expires' => time() - 3600, 'path' => '/')); wp_safe_redirect(home_url('/' . ($q === 'stats' ? 'stats' : 'crm') . '/')); exit; }
    $contas = bap_crm_contas();
    if ($contas && isset($_POST['bap_u'])) {
        $ip = bap_crm_ip(); $k = 'bap_crm_f_' . $ip; $n = (int) get_transient($k);
        if ($n >= 6) { status_header(429); echo bap_crm_login_html('Muitas tentativas. Aguarde 15 minutos.'); exit; }
        $u = sanitize_text_field(wp_unslash($_POST['bap_u'])); $pw = (string) wp_unslash($_POST['bap_p'] ?? '');
        foreach ($contas as $c) {
            if (hash_equals($c['u'], $u) && wp_check_password($pw, $c['h'])) {
                bap_crm_cookie_emitir($c); bap_crm_audit_login($c);
                delete_transient($k); wp_safe_redirect($c['papel'] === 'admin' || $q !== 'admin' ? $dest : home_url('/crm/')); exit;
            }
        }
        set_transient($k, $n + 1, 900); bap_crm_audit('login_falhou', 'usuario: ' . $u);
        echo bap_crm_login_html('Usuário ou senha incorretos.'); exit;
    }
    $papel = bap_crm_papel();
    if ($papel === '') {
        if ($contas) { echo bap_crm_login_html(); exit; }
        wp_safe_redirect(wp_login_url($dest)); exit;
    }
    if (!bap_crm_autorizado()) { echo bap_crm_login_html('Acesso temporariamente suspenso. Fale com o responsável pelo sistema.'); exit; }
    if ($q === 'admin' && $papel !== 'admin') { wp_safe_redirect(home_url('/crm/')); exit; }
    if ($q === 'stats' && !bap_crm_pode('stats')) { wp_safe_redirect(home_url('/crm/')); exit; }
    $ga = (string) get_option('bap_ga4', ''); $l = bap_lead_cfg();
    $ef = bap_crm_perm(); if ($papel === 'admin') foreach ($ef as $kk => $vv) $ef[$kk] = true;
    $cfg = array('api' => esc_url_raw(rest_url('autopilot/v1/crm')), 'del' => esc_url_raw(rest_url('autopilot/v1/crm-apagar')), 'log' => esc_url_raw(rest_url('autopilot/v1/crm-log')), 'dados' => esc_url_raw(rest_url('autopilot/v1/stats-dados')), 'salvar' => esc_url_raw(rest_url('autopilot/v1/stats-cfg')),
                 'adm' => esc_url_raw(rest_url('autopilot/v1/crm-admin')), 'rest' => esc_url_raw(rest_url('autopilot/v1/crm-restaurar')), 'nonce' => wp_create_nonce('wp_rest'),
                 'papel' => $papel, 'perm' => $ef, 'inicio' => (string) (((array) get_option('bap_stats_cfg', array()))['inicio'] ?? ''), 'u_crm' => home_url('/crm/'), 'u_stats' => home_url('/stats/'), 'u_admin' => home_url('/crm/admin/'),
                 'site' => (string) ($l['empresa'] ?? get_bloginfo('name')), 'ga' => preg_match('/^G-[A-Z0-9]{4,16}$/', $ga) ? $ga : '', 'mp' => (bool) get_option('bap_ga4_secret', ''),
                 'wa' => preg_replace('/\D+/', '', (string) ($l['whatsapp'] ?? '')), 'sair' => bap_crm_sessao() !== null);
    echo $q === 'stats' ? bap_stats_pagina($cfg) : ($q === 'admin' ? bap_crm_admin_pagina($cfg) : bap_crm_pagina($cfg)); exit;
});
function bap_crm_audit_login($c) { $l = get_option('bap_crm_audit', array()); if (!is_array($l)) $l = array(); $ip = isset($_SERVER['REMOTE_ADDR']) ? preg_replace('/(\d+)$/', 'x', preg_replace('/[^0-9a-f.:]/i', '', (string) $_SERVER['REMOTE_ADDR'])) : '';
    $l[] = array('t' => current_time('mysql'), 'u' => $c['u'], 'p' => $c['papel'], 'a' => 'entrou', 'd' => '', 'ip' => $ip); if (count($l) > 500) $l = array_slice($l, -500); update_option('bap_crm_audit', $l, false); }
add_action('rest_api_init', function () {
    $adm = function () { return current_user_can('manage_options'); };
    register_rest_route('autopilot/v1', '/crm-acesso', array('methods' => 'POST', 'permission_callback' => $adm, 'callback' => function ($r) {
        $u = sanitize_text_field((string) $r->get_param('usuario')); $pw = (string) $r->get_param('senha'); $papel = $r->get_param('papel') === 'admin' ? 'admin' : 'cliente';
        $outro = $papel === 'admin' ? (bap_crm_auth()['u'] ?? '') : ((get_option('bap_crm_admin')['u'] ?? ''));
        if ($u && $pw && strcasecmp($u, (string) $outro) !== 0) update_option($papel === 'admin' ? 'bap_crm_admin' : 'bap_crm_auth', array('u' => $u, 'h' => wp_hash_password($pw)), false);
        $c = get_option('bap_stats_cfg', array()); if (!is_array($c)) $c = array();
        foreach (array('mensalidade', 'ticket', 'cpc', 'margem') as $k) if ($r->get_param($k) !== null) $c[$k] = (float) $r->get_param($k);
        update_option('bap_stats_cfg', $c, false);
        return array('ok' => true, 'papel' => $papel, 'usuario' => $u, 'cfg' => $c);
    }));
    register_rest_route('autopilot/v1', '/stats-cfg', array('methods' => 'POST', 'permission_callback' => function () { return bap_crm_autorizado(); }, 'callback' => function ($r) {
        if (!bap_crm_pode('valores')) return bap_crm_nao();
        $c = get_option('bap_stats_cfg', array()); if (!is_array($c)) $c = array(); $mud = array();
        foreach (array('mensalidade', 'ticket', 'cpc_padrao', 'margem', 'gestor') as $k) if ($r->get_param($k) !== null) { $v = max(0, min(1000000, (float) $r->get_param($k))); if (!isset($c[$k]) || (float) $c[$k] !== $v) $mud[] = $k . '=' . $v; $c[$k] = $v; }
        if ($r->get_param('inicio') !== null) { $i = (string) $r->get_param('inicio'); $i = preg_match('/^\d{4}-\d{2}-\d{2}$/', $i) ? $i : ''; if (($c['inicio'] ?? '') !== $i) $mud[] = 'inicio=' . $i; $c['inicio'] = $i; }
        if (is_array($r->get_param('cpc_kw'))) { $m = array(); foreach ($r->get_param('cpc_kw') as $q => $v) { $q = mb_substr(sanitize_text_field((string) $q), 0, 120); $v = max(0, min(500, (float) $v)); if ($q !== '' && $v > 0) $m[$q] = $v; } if ($m != ($c['cpc_kw'] ?? array())) $mud[] = 'cpc por palavra'; $c['cpc_kw'] = $m; }
        update_option('bap_stats_cfg', $c, false); if ($mud) bap_crm_audit('valores', implode(', ', $mud)); return array('ok' => true, 'cfg' => $c);
    }));
    register_rest_route('autopilot/v1', '/stats-dados', array('methods' => 'POST', 'permission_callback' => $adm, 'callback' => function ($r) {
        $d = $r->get_json_params(); if (is_array($d)) update_option('bap_stats_snap', $d, false); return array('ok' => true);
    }));
    register_rest_route('autopilot/v1', '/stats-agora', array('methods' => 'GET', 'permission_callback' => function () { return bap_crm_autorizado(); }, 'callback' => function () {
        bap_sem_cache();
        $o = get_transient('bap_online'); if (!is_array($o)) $o = array(); $t = time(); $n = 0; $pg = array();
        foreach ($o as $x) { if ($t - (int) $x[0] <= 120) { $n++; $pg[$x[1] ?: '/'] = (isset($pg[$x[1] ?: '/']) ? $pg[$x[1] ?: '/'] : 0) + 1; } }
        arsort($pg); return array('agora' => $n, 'paginas' => array_slice($pg, 0, 5, true));
    }));
    register_rest_route('autopilot/v1', '/stats-dados', array('methods' => 'GET', 'permission_callback' => function () { return bap_crm_autorizado(); }, 'callback' => function () {
        bap_sem_cache();
        global $wpdb; $t = bap_crm_tabela(); $l = bap_lead_cfg(); $v = get_option('bap_visitas', array());
        return array('cfg' => array_merge(array('empresa' => (string) ($l['empresa'] ?? get_bloginfo('name')), 'servico' => (string) ($l['servico'] ?? ''), 'cidade' => (string) ($l['cidade'] ?? ''),
                       'url' => home_url('/')), (array) get_option('bap_stats_cfg', array())),
                     'visitas' => $v, 'snap' => get_option('bap_stats_snap', array()), 'agora' => current_time('mysql'),
                     'leads' => $wpdb->get_results("SELECT id,criado,canal,etapa,origem,meio,pagina,pagina_entrada,local,valor,fechado_em FROM $t WHERE etapa<>'lixeira' ORDER BY id DESC LIMIT 4000", ARRAY_A));
    }));
});
function bap_manual_html() {
    return <<<'MAN'
<h3 class="ms">Visão geral</h3><p>O sistema tem duas telas que trabalham juntas: o <b>CRM</b>, onde você acompanha cada pessoa que procurou o seu serviço, e a tela de <b>Resultados</b> (<code>/stats</code>), que mostra quanto o site trouxe de visitas, contatos e vendas, e quanto isso valeria em anúncios.</p><ul><li><b>CRM:</b> a sua lista de clientes em potencial. Cada clique no WhatsApp, cada ligação pelo site e cada pedido de orçamento vira um cartão. Você move o cartão de etapa até a venda.</li><li><b>Resultados:</b> os números do site no período que você escolher, com funil, origem das visitas, palavras do Google e simulação de retorno.</li><li><b>Tudo atualiza sozinho.</b> Os cliques e os pedidos entram no CRM na hora. Os números do Google chegam com pequeno atraso, explicado nas seções abaixo.</li></ul><p>A regra que vale para o sistema inteiro: o que o site mede sozinho são <b>cliques e pedidos</b>. O que acontece depois, como a conversa, o orçamento e a venda, só o sistema sabe quando <b>você</b> move o cartão no CRM.</p><h3 class="ms">Como entrar e navegar</h3><ol><li>Abra o endereço do CRM do seu site (<code>seusite.com.br/crm</code>) e entre com o usuário e a senha que você recebeu.</li><li>No topo do CRM há o botão <b>Resultados</b>, que leva à tela de números. Na tela de Resultados, o botão <b>← Voltar ao CRM</b> traz você de volta.</li><li>O link <b>sair</b> encerra a sua sessão. Use-o em computadores que não são seus.</li></ol><p>A senha é definida pelo administrador do sistema; peça a troca a ele quando precisar. Depois de várias tentativas erradas seguidas, o sistema bloqueia a entrada por alguns minutos, para proteger os seus dados.</p><p>O acesso pode ter limites definidos pelo administrador do sistema. Se um botão não aparecer ou uma ação for recusada, é porque essa permissão não está liberada para a sua conta.</p><h3 class="ms">CRM: acompanhando cada contato</h3><h4>Como os contatos chegam</h4><p>Três tipos de registro entram sozinhos no CRM:</p><ul><li><b>Pedido de orçamento (formulário):</b> entra no quadro, na coluna <b>Novos</b>, já com nome e telefone.</li><li><b>Clique no WhatsApp:</b> aparece na lista <b>Cliques ainda sem identificação</b>. O sistema sabe que alguém clicou, mas não sabe quem é nem se a conversa aconteceu.</li><li><b>Clique no telefone:</b> o mesmo caso do WhatsApp.</li></ul><p>Quando você realmente falar com a pessoa de um clique, aperte <b>Identificar</b>. O cartão abre já na etapa <b>Contatados</b> para você colocar nome, telefone e o que foi combinado. É assim que um clique vira um contato confirmado. O botão <b>×</b> manda um clique para a lixeira, caso seja engano ou teste; só o administrador consegue restaurá-lo.</p><p>Para registrar alguém que chamou por outro caminho (indicação, conversa no Instagram), use <b>+ Novo contato</b>.</p><h4>As etapas do quadro</h4><div class="tw"><table><tr><th>Etapa</th><th>Quando usar</th></tr><tr><td>Novos</td><td>Entrou um pedido e você ainda não respondeu.</td></tr><tr><td>Contatados</td><td>Você já falou com a pessoa.</td></tr><tr><td>Orçamento enviado</td><td>O valor foi passado e você espera a resposta.</td></tr><tr><td>Agendados</td><td>O serviço está marcado.</td></tr><tr><td>Fechados</td><td>O serviço foi vendido. Informe o valor.</td></tr><tr><td>Perdidos</td><td>A pessoa não fechou. Informe o motivo.</td></tr></table></div><p>Para mudar um contato de etapa, <b>arraste o cartão</b> para a coluna ou abra o cartão e troque a etapa. Ao marcar <b>Fechado</b>, o sistema pede o valor da venda; ao marcar <b>Perdido</b>, pede o motivo. Sem esses dados, os relatórios de receita e de perdas ficam incompletos.</p><p>O quadro também pode ser visto como <b>lista</b>, que permite ordenar por entrada, nome, etapa, origem, valor e retorno.</p><h4>O que dá para guardar em cada contato</h4><ul><li>Nome, telefone, e-mail e o serviço pedido.</li><li><b>Prioridade:</b> alta, normal ou baixa.</li><li><b>Valor</b> do serviço, em reais.</li><li><b>Próximo contato:</b> a data em que você quer retomar. O sistema avisa no topo quando há retornos atrasados ou marcados para hoje.</li><li><b>Tags</b> para classificar, como Urgente, Empresa, Residencial, Orçamento alto, Cliente recorrente, Indicação e Retornar. Você pode criar as suas.</li><li><b>Observações</b> livres e um <b>histórico</b> automático de tudo o que mudou no cartão.</li><li>Se o telefone já existir no CRM, o sistema avisa que o contato pode estar <b>duplicado</b>.</li></ul><h4>Buscar, filtrar e exportar</h4><ul><li>A caixa de busca procura por nome, telefone, e-mail, tag, observação e serviço. Aperte a tecla <b>/</b> para ir direto a ela.</li><li>Os filtros combinam origem, tag, prioridade, canal (WhatsApp, telefone, formulário ou manual) e retorno (hoje, atrasados, agendados ou sem retorno marcado). <b>Limpar</b> zera tudo.</li><li>O seletor de período aceita 7, 30 e 90 dias, tudo, <b>desde o início do aluguel</b> e datas personalizadas.</li><li><b>Exportar</b> gera uma planilha CSV com os contatos filtrados, que abre no Excel.</li></ul><h4>O que o CRM resume para você</h4><p>No alto do CRM ficam os indicadores do período: contatos pelo site, leads registrados, contatos em andamento (com o valor em aberto), vendas fechadas, receita, vendas vindas da busca orgânica, a taxa de contato para venda e o ticket médio. Mais abaixo, o CRM mostra <b>vendas por origem</b>, <b>vendas por página de entrada</b> e os <b>motivos de perda</b>.</p><h3 class="ms">Resultados: os indicadores do topo</h3><p>Os cartões do topo da tela de Resultados seguem o <b>período</b> escolhido no alto da página. A tabela abaixo diz de onde vem cada número e o que ele significa na prática.</p><div class="tw"><table><tr><th>Indicador</th><th>O que conta</th><th>De onde vem</th></tr><tr><td>Visitas no site</td><td>Cada página aberta por um visitante. Quem abre três páginas conta três vezes. Não contam robôs nem você logado no painel do site.</td><td>Contador do próprio site, sem cookies</td></tr><tr><td>Cliques vindos do Google</td><td>Pessoas que viram o seu site no Google e clicaram.</td><td>Google Search Console</td></tr><tr><td>Vezes que apareceu no Google</td><td>Quantas vezes o site foi exibido nos resultados de busca, clicando ou não.</td><td>Google Search Console</td></tr><tr><td>Cliques no WhatsApp</td><td>Cliques no botão ou link de WhatsApp do site.</td><td>Site</td></tr><tr><td>Cliques no telefone</td><td>Cliques no link de ligação do site.</td><td>Site</td></tr><tr><td>Pedidos de orçamento (formulário)</td><td>Formulários enviados, com nome e telefone.</td><td>Site</td></tr><tr><td>Contatos recebidos</td><td>Soma dos cliques no WhatsApp, cliques no telefone e pedidos de orçamento.</td><td>Site</td></tr><tr><td>Atendidos</td><td>Contatos que você moveu no CRM para Contatado ou além.</td><td>CRM, a partir do seu trabalho</td></tr><tr><td>Visitas que viraram contato</td><td>Contatos recebidos divididos pelas visitas do período.</td><td>Cálculo do sistema</td></tr><tr><td>Vendas fechadas</td><td>Cartões que você marcou como Fechado.</td><td>CRM</td></tr><tr><td>Receita das vendas</td><td>Soma dos valores dos cartões Fechados.</td><td>CRM</td></tr><tr><td>Retorno sobre o investimento</td><td>Receita das vendas dividida pelo aluguel do período. Em 1,8x, cada R$ 1 de aluguel gerou R$ 1,80 de venda.</td><td>Cálculo do sistema</td></tr></table></div><h4>Por que &quot;contatos recebidos&quot; não é o mesmo que &quot;atendidos&quot;</h4><p>O site mede sozinho os <b>cliques</b> e os <b>pedidos de orçamento</b>. Um clique mostra interesse, mas o sistema não tem como saber se a pessoa mandou a mensagem, completou a ligação ou desistiu no meio do caminho. Por isso a tela separa dois números:</p><ul><li><b>Contatos recebidos:</b> tudo o que o site registrou. É automático.</li><li><b>Atendidos:</b> o que você confirmou no CRM. Depende de você usar o <b>Identificar</b> e mover os cartões.</li></ul><p>Se os atendidos ficarem muito abaixo dos contatos recebidos, há cliques que ainda não foram tratados no CRM, ou cliques que não viraram conversa.</p><p>O mesmo clique não é contado de novo se a mesma conexão clicar outra vez nos 30 minutos seguintes. Isso evita inflar o número com cliques repetidos.</p><h4>Pessoas no site agora</h4><p>O aviso no topo da tela mostra quantas pessoas estão com o site aberto neste momento, e quais páginas estão vendo. Uma pessoa continua contada por cerca de 2 minutos depois do último sinal do navegador dela. Se ela bloquear a tela do celular ou trocar de aba, deixa de aparecer. O número atualiza sozinho a cada 20 segundos.</p><h3 class="ms">Funil, origem e horários</h3><h4>Seu funil em números reais</h4><p>O funil mostra o caminho de quem visitou o site, da primeira página até a venda. Entre uma etapa e a seguinte aparece a porcentagem que continuou.</p><ol><li><b>Visitas no site:</b> todas as páginas abertas no período.</li><li><b>Contatos:</b> cliques no WhatsApp, cliques no telefone e pedidos de orçamento. A porcentagem mostra quantas visitas viraram contato.</li><li><b>Atendidos:</b> contatos que você moveu no CRM para Contatado ou além.</li><li><b>Orçamentos enviados:</b> cartões em Orçamento enviado, Agendado ou Fechado.</li><li><b>Vendas fechadas:</b> cartões Fechados, com o valor médio de cada venda.</li><li><b>Em vendas (R$):</b> a receita total.</li></ol><p>Os degraus abaixo dos contatos dependem de você manter o CRM atualizado. Se você não move os cartões, o funil para nos contatos, mesmo que as vendas tenham acontecido.</p><h4>De onde vêm as visitas</h4><p>Mostra os canais que trouxeram gente ao site: busca orgânica (Google e Bing), acesso direto, anúncios pagos, redes sociais e outros sites. Os dados vêm do Google Analytics e cobrem os últimos 28 dias, independente do período escolhido na tela. Enquanto o Analytics não tiver dados do seu site, o sistema mostra no lugar a origem dos contatos do período escolhido.</p><h4>Como as pessoas entram em contato</h4><p>Conta quantos contatos vieram por WhatsApp, telefone e formulário. Serve para decidir qual canal merece mais atenção: se a maioria chama pelo WhatsApp, é ali que alguém precisa responder rápido.</p><h4>Dias e horários com mais contatos</h4><p>Separa os contatos por dia da semana e por faixa do dia: manhã, tarde, noite e madrugada. O dia e a faixa de maior movimento aparecem destacados, e a frase abaixo do gráfico resume os dois. Use para saber quando ter alguém atendendo.</p><h4>Gráficos e tabelas</h4><ul><li><b>Visitas por dia</b> e <b>Contatos por dia:</b> a evolução no período. No filtro de 24 horas, os gráficos passam a ser hora a hora.</li><li><b>Páginas que geram contato:</b> as páginas do site por onde as pessoas entraram antes de chamar, com as palavras do Google que levam até cada uma.</li><li><b>Vendas fechadas:</b> as vendas do período agrupadas por origem, com a receita de cada uma.</li></ul><h3 class="ms">Palavras do Google e custo em anúncios</h3><h4>Palavras que trazem clientes</h4><p>Lista as buscas do Google em que o seu site apareceu nos últimos 90 dias, com quatro dados por palavra:</p><ul><li><b>Cliques:</b> quantas pessoas clicaram no seu site depois dessa busca.</li><li><b>Aparições:</b> quantas vezes o site foi mostrado para essa busca.</li><li><b>Posição:</b> onde o site aparece na lista do Google. Posição 1 é o topo; acima de 10 já é a segunda página, onde quase ninguém clica.</li></ul><p>Um site novo costuma ter muitas aparições e poucos cliques no começo. Conforme o site sobe de posição, os cliques crescem.</p><h4>Palavras reais que trouxeram visitas</h4><p>Mostra só as palavras que <b>de fato geraram clique ou visita</b>, ao contrário da lista completa abaixo. Duas fontes alimentam essa tabela:</p><ul><li><b>Busca natural:</b> palavras com pelo menos um clique no Search Console.</li><li><b>Anúncios e links com palavra:</b> palavras gravadas quando o endereço do anúncio traz <code>utm_term={keyword}</code>. Quem faz o anúncio no Google Ads precisa incluir isso no modelo de acompanhamento.</li></ul><p>O Google não informa a palavra de quem chegou pela busca natural até que ela vire clique no Search Console, e esse dado chega com algumas horas de atraso. Se a tabela estiver vazia, ainda não há palavra registrada; ela aparece sozinha quando houver.</p><h4>Quanto custaria cada palavra no Google Ads</h4><p>Esta tabela responde a uma pergunta: se em vez de aparecer de graça no Google você tivesse de pagar por esses cliques em anúncios, quanto custaria?</p><div class="tw"><table><tr><th>Coluna</th><th>O que significa</th></tr><tr><td>Cliques (90 dias)</td><td>Cliques que a palavra trouxe de graça.</td></tr><tr><td>Custo por clique</td><td>Quanto o Google Ads cobraria por um clique nessa palavra. A linha abaixo do valor diz a fonte: &quot;dado do Google Ads&quot; (valor real da plataforma) ou &quot;estimado&quot; (média de mercado para o serviço e a cidade).</td></tr><tr><td>Custo de 100 cliques</td><td>O custo por clique multiplicado por 100, para comparar palavras.</td></tr><tr><td>Custo em anúncios</td><td>Cliques da palavra multiplicados pelo custo por clique.</td></tr><tr><td>Contatos estimados</td><td>Cliques da palavra multiplicados pela taxa de contato do seu site.</td></tr><tr><td>Custo por contato</td><td>Custo em anúncios dividido pelos contatos estimados.</td></tr></table></div><p>A linha final soma tudo e mostra a média dos custos por clique. Quando houver cliques, o texto abaixo da tabela compara o que você pagaria em anúncios com o aluguel do site no mesmo período.</p><p>Se você souber o custo por clique real da sua conta, pode <b>editar o valor na tabela</b>. O sistema guarda o número e passa a usá-lo nos cálculos e nas simulações. A edição só aparece se o administrador liberou essa permissão para a sua conta.</p><h3 class="ms">Simulações e retorno sobre o investimento</h3><p>A simulação compara o <b>seu site</b> com <b>anúncios pagos</b> usando o mesmo tráfego: se o site recebe 1.000 visitas, os anúncios compram 1.000 cliques. Os números iniciais vêm dos seus dados reais, e você pode mexer nos controles para ver outros cenários. Nada do que você move na simulação altera os seus dados verdadeiros.</p><h4>Simulação 1: resumo</h4><p>Mostra dois funis lado a lado, o do site e o dos anúncios, seguidos de uma tabela comparativa. Os controles ficam à esquerda:</p><ul><li><b>Visitas por mês</b> no site e cliques comprados nos anúncios.</li><li><b>Quantos chamam:</b> a porcentagem de visitas que viram contato (WhatsApp, telefone ou formulário).</li><li><b>Quantos fecham:</b> a porcentagem de contatos que viram venda.</li><li><b>Valor médio de cada venda.</b></li><li><b>Aluguel do site</b> por mês.</li><li><b>Custo por clique</b> no Google Ads.</li><li><b>Gestor de tráfego pago</b> por mês: o valor que uma agência ou profissional cobraria para cuidar dos anúncios.</li></ul><p>A taxa de contato e a de fechamento valem para os dois lados. O que muda entre site e anúncios é o custo.</p><h4>Simulação 2: completa</h4><p>Mostra os mesmos funis e uma tabela mais detalhada em reais: contatos, vendas, receita, custo dos cliques, gestor, investimento do mês, resultado, retorno em porcentagem, custo por contato e custo por venda. Ela usa os mesmos controles da Simulação 1: ao mexer em um, o outro acompanha.</p><h4>Como o custo dos anúncios é calculado</h4><p>Nos anúncios você paga por <b>clique</b>, e não por quem chama no WhatsApp. Os cliques que não viram contato também custam.</p><ul><li><b>Custo dos anúncios</b> = cliques × custo por clique + gestor de tráfego.</li><li><b>Custo do site</b> = o aluguel mensal.</li><li><b>Resultado</b> = receita das vendas − custo.</li><li><b>Retorno em %</b> = resultado ÷ custo × 100.</li></ul><p>A frase final da simulação resume a diferença: quanto o site economiza por mês e em 12 meses, e quantas vendas por mês o aluguel precisa gerar para se pagar.</p><h4>Ajustar valores</h4><p>No bloco <b>Ajustar valores</b> você informa o aluguel mensal, o valor médio das vendas, o custo do gestor de tráfego e a <b>data de início do aluguel</b>. Esses valores ficam salvos e alimentam o retorno sobre o investimento e a opção de período &quot;Desde o início do aluguel&quot;. Os números que vêm do Google, como cliques e visitas, não são editáveis.</p><p>As simulações são uma projeção feita com os números informados e não garantem resultado.</p><h3 class="ms">Período, atualização e impressão</h3><h4>Escolhendo o período</h4><p>O seletor no topo da tela de Resultados muda todos os números de uma vez:</p><ul><li><b>Últimas 24 horas:</b> visitas e contatos hora a hora. As visitas combinam o contador do site com o Google Analytics, e vale o maior valor de cada hora.</li><li><b>7, 30 ou 90 dias.</b></li><li><b>Desde o início do aluguel:</b> mede a partir da data em que você começou a usar o site, para não misturar com períodos anteriores. Informe a data em <b>Ajustar valores</b>.</li><li><b>Personalizado:</b> você escolhe as datas de início e fim.</li></ul><p>O contador de visitas só guarda dados a partir do dia em que foi instalado no site. Períodos anteriores a isso aparecem sem visitas.</p><h4>Quando cada número se atualiza</h4><div class="tw"><table><tr><th>Dado</th><th>Atualização</th></tr><tr><td>Pessoas no site agora</td><td>A cada 20 segundos</td></tr><tr><td>Visitas, cliques e pedidos de orçamento</td><td>Na hora em que acontecem; a tela recarrega os dados sozinha a cada minuto</td></tr><tr><td>Cards de vendas e atendidos</td><td>Na hora em que você move o cartão no CRM</td></tr><tr><td>Cliques e aparições no Google</td><td>Chegam com algumas horas de atraso e são carregados pelo sistema pelo menos uma vez por dia</td></tr><tr><td>Origem das visitas e Analytics</td><td>Mesma rotina dos dados do Google</td></tr></table></div><p>O rodapé da tela informa a data e a hora da última atualização. O botão <b>↻ Atualizar</b> recarrega os dados do site na hora: a tela muda para &quot;Atualizando…&quot; e depois mostra &quot;Atualizado&quot; com o horário. Ele não força o Google a entregar números mais novos do que já tem.</p><p>Se você estiver mexendo na simulação, a atualização automática espera, para não apagar os valores que você escolheu.</p><h4>Imprimir ou salvar em PDF</h4><p>O botão <b>Imprimir / PDF</b> prepara a página para papel A4, com as cores, os gráficos e as tabelas. Os controles ficam de fora da folha, e as Simulações 1 e 2 saem em sequência. Na janela de impressão, escolha &quot;Salvar como PDF&quot; para gerar um arquivo, e use o nome sugerido, que traz o nome da empresa.</p><p>Para o relatório sair completo, escolha o período desejado antes de imprimir: o PDF mostra exatamente o período que está na tela.</p><h3 class="ms">Glossário e boas práticas</h3><div class="tw"><table><tr><th>Termo</th><th>Significado</th></tr><tr><td>Lead</td><td>Uma pessoa registrada no CRM, com ou sem nome ainda.</td></tr><tr><td>Clique</td><td>Alguém tocou no botão de WhatsApp ou de telefone. Não garante conversa.</td></tr><tr><td>Pedido de orçamento</td><td>Formulário enviado pelo site, com nome e telefone.</td></tr><tr><td>Atendido</td><td>Contato que você confirmou no CRM, a partir de Contatado.</td></tr><tr><td>Visita</td><td>Página aberta no site. A mesma pessoa pode gerar várias.</td></tr><tr><td>Visitante (Analytics)</td><td>Pessoa única. O Analytics conta visitantes, não páginas, por isso o número é menor que o de visitas.</td></tr><tr><td>Aparição</td><td>O site foi mostrado no Google, clicando ou não.</td></tr><tr><td>Posição</td><td>Lugar do site na lista do Google. 1 é o topo.</td></tr><tr><td>Custo por clique (CPC)</td><td>Valor que o Google Ads cobra por um clique em determinada palavra.</td></tr><tr><td>Ticket médio</td><td>Valor médio de cada venda.</td></tr><tr><td>Retorno sobre o investimento</td><td>Quanto o site devolveu em vendas em relação ao que custou.</td></tr></table></div><h4>Para os números fazerem sentido</h4><ol><li><b>Use o Identificar.</b> Cada clique que virou conversa deve ser identificado no CRM, e cada clique enganoso deve ser descartado com o <b>×</b>.</li><li><b>Mova os cartões.</b> O funil, a taxa de fechamento e o retorno dependem de você registrar Contatado, Orçamento, Agendado e Fechado.</li><li><b>Informe o valor ao fechar.</b> Sem valor, a receita e o retorno ficam zerados.</li><li><b>Informe o motivo ao perder.</b> Ele aparece nos relatórios de perda e ajuda a melhorar o atendimento.</li><li><b>Marque o próximo contato.</b> O aviso de retornos atrasados evita perder cliente por esquecimento.</li><li><b>Confira o início do aluguel.</b> A data em Ajustar valores define o período &quot;Desde o início do aluguel&quot;.</li></ol><h4>Limites que valem a pena conhecer</h4><ul><li>Visitas por hora só existem a partir da atualização em que esse recurso entrou; antes disso, o Analytics preenche as horas.</li><li>O Google pode demorar horas, ou até dois dias, para consolidar os números mais recentes.</li><li>As palavras da busca natural só aparecem depois que alguém clica no seu site.</li><li>As simulações são projeções, não promessas.</li></ul><p>Em caso de dúvida ou de um número que não pareça certo, tire um print da tela com o período visível e envie ao responsável pelo sistema.</p>
MAN;
}
function bap_manual_css() {
    return '#man{display:none;max-width:860px;margin:0 auto;padding:18px 16px 60px;color:#14212b;font:15px/1.6 system-ui,-apple-system,Segoe UI,sans-serif}#man.on{display:block}#man h2{font-size:24px;margin:6px 0 4px;color:#0b3b5c}#man .sub{color:#5b6b78;margin:0 0 14px}#man h3.ms{font-size:19px;margin:30px 0 8px;padding-top:14px;border-top:2px solid #dfe6ec;color:#0b3b5c}#man h4{font-size:15.5px;margin:20px 0 6px;color:#14212b}#man p{margin:8px 0}#man ul,#man ol{padding-left:22px;margin:8px 0}#man li{margin:5px 0}#man code{background:#eef2f5;border-radius:5px;padding:1px 6px;font-size:13px}#man .tw{overflow-x:auto;margin:10px 0}#man table{width:100%;border-collapse:collapse;background:#fff;border-radius:10px;overflow:hidden;font-size:14px}#man th,#man td{padding:8px 10px;border-bottom:1px solid #edf1f4;text-align:left;vertical-align:top}#man th{background:#f1f5f8;color:#41525f}#man .ix{background:#fff;border-radius:12px;padding:12px 16px;box-shadow:0 1px 3px rgba(0,0,0,.07);margin:12px 0 4px}#man .ix b{display:block;margin-bottom:4px}#man .ix a{display:inline-block;margin:3px 12px 3px 0;color:#0f5e8c;text-decoration:none;font-size:14px}#man .ix a:hover{text-decoration:underline}#man .vt{display:inline-block;margin-bottom:6px;background:#0b3b5c;color:#fff;border:0;border-radius:9px;padding:9px 14px;font:700 14px system-ui;cursor:pointer}.bmb{color:#cfe8fb;border:1px solid rgba(255,255,255,.35);background:transparent;border-radius:9px;padding:8px 12px;font:inherit;font-size:14px;cursor:pointer;margin-right:10px}.bmb.on{background:#fff;color:#0b3b5c}@media print{#man{max-width:none;padding:0}#man .vt,#man .ix{display:none}}';
}
function bap_manual_js() {
    return <<<'JS'
(function(){var m=document.getElementById("man"),b=document.getElementById("bm");if(!m||!b)return;
var ix=m.querySelectorAll("h3.ms"),l="";for(var i=0;i<ix.length;i++){ix[i].id="m"+i;l+='<a href="#m'+i+'" data-i="'+i+'">'+ix[i].textContent+'</a>'}
document.getElementById("mix").innerHTML="<b>Neste manual</b>"+l;
document.getElementById("mix").onclick=function(e){var a=e.target.closest&&e.target.closest("a");if(!a)return;e.preventDefault();document.getElementById("m"+a.getAttribute("data-i")).scrollIntoView({behavior:"smooth"})};
var alvos=document.querySelectorAll("[data-vm]");
function abrir(on){m.className=on?"on":"";b.className="bmb"+(on?" on":"");b.textContent=on?"← Sair do manual":"📖 Manual";for(var i=0;i<alvos.length;i++)alvos[i].style.display=on?"none":"";if(on)window.scrollTo(0,0);try{history.replaceState(null,"",on?"#manual":location.pathname+location.search)}catch(e){}}
b.onclick=function(){abrir(m.className!=="on")};document.getElementById("mvt").onclick=function(){abrir(false)};
if(location.hash==="#manual")abrir(true);})();
JS;
}
function bap_manual_bloco() {
    return '<div id="man"><button class="vt" id="mvt">← Voltar</button><h2>Manual do sistema</h2><p class="sub">CRM e tela de Resultados do seu site</p><div class="ix" id="mix"></div>' . bap_manual_html() . '</div>';
}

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
#hl a{color:#cfe8fb;margin-right:12px;text-decoration:none;font-size:14px}.fl{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;align-items:center}.fl input,.fl select,.fl button{font:inherit;padding:8px 10px;border:1px solid #cdd8df;border-radius:8px;background:#fff}.fl input{flex:1;min-width:180px}.fl button.on{background:#0b3b5c;color:#fff;border-color:#0b3b5c}#nres{color:#5b6b78;font-size:13px}#al a{display:block;background:#fff4e5;color:#b45309;padding:10px 14px;border-radius:10px;margin-bottom:12px;text-decoration:none;font-weight:700}
.tw{overflow-x:auto}.c select.mv{width:auto;margin:0;padding:5px;font-size:12px}.mb{max-height:92vh;overflow:auto}#md{position:fixed;inset:0;background:rgba(0,0,0,.45);display:none;align-items:center;justify-content:center;padding:14px;z-index:9}#md>div{background:#fff;border-radius:14px;padding:16px;width:100%;max-width:640px}
.mb h3{margin:0 0 10px}.mb h3 small{font-weight:400;color:#5b6b78;font-size:12px}.mb .g{display:grid;grid-template-columns:1fr 1fr;gap:10px}.mb label{font-size:12.5px;color:#41525f;display:block;margin-top:6px}.mb input,.mb select,.mb textarea{width:100%;margin-top:3px;font:inherit;padding:8px;border:1px solid #cdd8df;border-radius:8px}.mb .tg{margin:10px 0}.chip{cursor:pointer;opacity:.45;padding:4px 10px;font-size:12.5px}.chip.on{opacity:1;outline:2px solid #4c2fa3}.hs{max-height:130px;overflow:auto;font-size:13px;margin-top:6px}.hs div{padding:3px 0;border-bottom:1px solid #edf1f4}.mb .row a{display:inline-block}
@media(max-width:600px){.mb .g{grid-template-columns:1fr}}' . bap_manual_css() . '</style></head><body>'
    . '<header><h1>CRM · <span id="s"></span></h1><div><button id="bm" class="bmb" type="button">📖 Manual</button><span id="hl"></span><select id="per"><option value="7">7 dias</option><option value="30" selected>30 dias</option><option value="90">90 dias</option><option value="0">Tudo</option><option value="ini" id="oi">Desde o início do aluguel</option><option value="custom">Personalizado…</option></select><span id="pc" style="display:none"> <input type="date" id="de"> até <input type="date" id="ate"></span> <button class="btn" id="add">+ Novo contato</button></div></header>'
    . '<main data-vm><div id="al"></div><div class="kp" id="kp"></div><div class="fl"><input id="fq" placeholder="Buscar por nome, telefone, tag, observação... (tecla /)"><select id="fo"></select><select id="ft"></select><select id="fp"><option value="">Toda prioridade</option><option value="alta">🔥 Alta</option><option value="normal">Normal</option><option value="baixa">Baixa</option></select><select id="fc"><option value="">Todos os canais</option><option value="whatsapp">WhatsApp</option><option value="telefone">Telefone</option><option value="formulario">Formulário</option><option value="manual">Manual</option></select><select id="fr"><option value="">Qualquer retorno</option><option value="pend">Retornos de hoje/atrasados</option><option value="atrasado">Atrasados</option><option value="hoje">Hoje</option><option value="futuro">Agendados</option><option value="sem">Sem retorno marcado</option></select><button id="vk" class="on">Quadro</button><button id="vl">Lista</button><button id="cv">Exportar CSV</button><button id="lp">Limpar</button><span id="nres"></span></div><div class="pipe" id="pipe"></div><div id="lst" style="display:none"></div><h2>Cliques ainda sem identificação</h2><div id="cl"></div><h2>Vendas por origem</h2><div id="po"></div><h2>Vendas por página de entrada</h2><div id="pp"></div><h2>Motivos de perda</h2><div id="pm"></div></main><div id="md"></div>'
    . ($cfg['ga'] ? '<script async src="https://www.googletagmanager.com/gtag/js?id=' . esc_attr($cfg['ga']) . '"></script><script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments)}gtag("js",new Date());gtag("config",' . wp_json_encode($cfg['ga']) . ',{send_page_view:false});</script>' : '<script>function gtag(){}</script>')
    . bap_manual_bloco() . '<script>var C=' . $j . ';' . bap_crm_js() . '</script><script>' . bap_manual_js() . '</script></body></html>';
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
var P=C.perm||{};
function api(b,u){return fetch(u||C.api,{method:"POST",headers:H,body:JSON.stringify(b)}).then(function(r){return r.json()}).then(function(d){if(d&&d.code&&!d.ok){alert(d.message||"Ação não permitida.")}return d})}
function carregar(){return fetch(C.api,{headers:H}).then(function(r){return r.json()}).then(function(d){L=(d.leads||[]).filter(function(x){return x.etapa!=="lixeira"});HJ=(d.agora||"").slice(0,10);desenhar()})}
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
function janela(){var pv=$("per").value,lim=0,fim=Infinity,ini=C.inicio||"";if(pv==="custom"||pv==="ini"){var de=pv==="ini"?ini:($("de").value||ini),ate=pv==="custom"?$("ate").value:"";lim=de?new Date(de+"T00:00:00").getTime():0;fim=ate?new Date(ate+"T23:59:59").getTime():Infinity}else{var d=+pv;lim=d?Date.now()-d*864e5:0}return[lim,fim]}
function desenhar(){var jn=janela(),lim=jn[0],fim=jn[1],v=L.filter(function(x){var t=new Date(x.criado.replace(" ","T")).getTime();return t>=lim&&t<=fim});$("oi").style.display=C.inicio?"":"none";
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
 $("cl").innerHTML=cl.length?'<table><tr><th>Quando</th><th>Canal</th><th>Origem</th><th>Página</th><th></th></tr>'+cl.slice(0,40).map(function(x){return'<tr><td>'+esc(x.criado.slice(5,16))+'</td><td>'+esc(x.canal)+(x.local?" ("+esc(x.local)+")":"")+'</td><td>'+esc(OR[x.origem]||x.origem)+'</td><td>'+esc(path(x.pagina))+'</td><td><button onclick="ident('+x.id+')">Identificar</button> '+(P.apagar?'<button onclick="apagar('+x.id+')">×</button>':'')+'</td></tr>'}).join("")+'</table>':'<div class="k">Nenhum clique no período.</div>';
 function agrup(ch,arr){var m={};arr.forEach(function(x){var k=ch(x);m[k]=m[k]||{n:0,v:0};m[k].n++;m[k].v+=+x.valor});var a=Object.keys(m).sort(function(p,q){return m[q].v-m[p].v||m[q].n-m[p].n});return a.length?'<table><tr><th></th><th>Qtde</th><th>Receita</th></tr>'+a.map(function(k){return'<tr><td>'+esc(k)+'</td><td>'+m[k].n+'</td><td>'+R(m[k].v)+'</td></tr>'}).join("")+'</table>':'<div class="k">Ainda sem registros no período.</div>'}
 $("po").innerHTML=agrup(function(x){return OR[x.origem]||x.origem||"Não identificada"},fe);$("pp").innerHTML=agrup(function(x){return x.pagina_entrada||path(x.pagina)},fe);
 $("pm").innerHTML=agrup(function(x){return x.motivo||"Sem motivo informado"},ldA.filter(function(x){return x.etapa==="perdido"}))}
function fill(id,o,lb,tx,sel){var e=$(id),h='<option value="">'+tx+'</option>';Object.keys(o).sort().forEach(function(k){h+='<option value="'+esc(k)+'"'+(k===sel?" selected":"")+'>'+esc(lb(k))+'</option>'});if(e.innerHTML!==h)e.innerHTML=h}
function card(x){var tel=(x.telefone||"").replace(/\D/g,""),f=fu(x),h='<div class="c'+(x.prioridade==="alta"?" hot":"")+'" draggable="'+(P.mover?"true":"false")+'" ondragstart="event.dataTransfer.setData(\'text/plain\','+x.id+')" ondblclick="abrir('+x.id+')"><b onclick="abrir('+x.id+')" style="cursor:pointer">'+(x.prioridade==="alta"?"🔥 ":"")+esc(x.nome||"(sem nome)")+'</b>';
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
 +'<div class="row"><button class="btn" onclick="salvar()">Salvar</button><button onclick="fechar()">Cancelar</button>'+(id&&x.telefone?'<a class="wa" target="_blank" href="https://wa.me/'+(function(t){return t.length<=11?"55"+t:t})(x.telefone.replace(/\D/g,""))+'">WhatsApp</a><a href="tel:'+esc(x.telefone.replace(/\D/g,""))+'">Ligar</a>':"")+(id&&P.apagar?'<button style="margin-left:auto;color:#b00020" onclick="apagar('+id+')">Mover para a lixeira</button>':"")+'</div></div>';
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
function apagar(id){if(confirm("Mover este registro para a lixeira? Só o administrador pode restaurar."))api({id:id},C.del).then(function(){fechar();carregar()})}
function csv(){var d=filtra(L.filter(function(x){return x.etapa!=="clique"})),q=function(s){return'"'+String(s==null?"":s).replace(/"/g,'""')+'"'},h=["Entrada","Nome","Telefone","E-mail","Serviço","Etapa","Prioridade","Origem","Tags","Valor","Próximo contato","Motivo da perda","Observações"];
 var l=[h.map(q).join(";")].concat(d.map(function(x){return[x.criado,x.nome,x.telefone,x.email,x.servico,EN[x.etapa],x.prioridade,OR[x.origem]||x.origem,x.tags,x.valor,x.proximo,x.motivo,x.notas].map(q).join(";")}));
 var a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["﻿"+l.join("\n")],{type:"text/csv;charset=utf-8"}));a.download="contatos-"+HJ+".csv";a.click()}
function limpar(){F={q:"",o:"",t:"",p:"",c:"",r:""};["fq","fo","ft","fp","fc","fr"].forEach(function(i){$(i).value=""});desenhar()}
$("s").textContent=C.site;$("per").onchange=function(){var c=this.value==="custom";$("pc").style.display=c?"":"none";if(c&&!$("de").value){$("de").value=C.inicio||new Date(Date.now()-29*864e5).toISOString().slice(0,10);$("ate").value=new Date().toISOString().slice(0,10)}desenhar()};$("de").onchange=desenhar;$("ate").onchange=desenhar;$("add").onclick=function(){abrir(0)};
if(!P.criar)$("add").style.display="none";if(!P.exportar)$("cv").style.display="none";
$("hl").innerHTML=(P.stats?'<a href="'+C.u_stats+'">Resultados</a>':"")+(C.papel==="admin"?'<a href="'+C.u_admin+'">⚙ Administração</a>':"")+(C.sair?'<a href="?sair=1">sair</a>':"");
$("fq").oninput=function(){F.q=this.value;desenhar()};[["fo","o"],["ft","t"],["fp","p"],["fc","c"],["fr","r"]].forEach(function(p){$(p[0]).onchange=function(){F[p[1]]=this.value;desenhar()}});
$("vk").onclick=function(){V="kanban";desenhar()};$("vl").onclick=function(){V="lista";desenhar()};$("cv").onclick=csv;$("lp").onclick=limpar;
document.addEventListener("keydown",function(e){if(e.key==="Escape")fechar();if(e.key==="/"&&document.activeElement.tagName!=="INPUT"&&document.activeElement.tagName!=="TEXTAREA"){e.preventDefault();$("fq").focus()}});
carregar();
JS;
}

function bap_crm_admin_pagina($cfg) {
    $j = wp_json_encode($cfg);
    return '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Administração</title><style>'
    . '*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:#f1f5f8;color:#14212b}header{background:#1f2937;color:#fff;padding:14px 16px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}header h1{margin:0;font-size:18px}header a{color:#cbd5e1;margin-left:14px;text-decoration:none;font-size:14px}'
    . 'main{max-width:1100px;margin:0 auto;padding:16px;display:grid;gap:14px}.card{background:#fff;border-radius:14px;padding:16px 18px;box-shadow:0 1px 3px rgba(0,0,0,.07)}.card h2{margin:0 0 4px;font-size:17px}.s{color:#5b6b78;font-size:13px;margin:0 0 10px}'
    . '.sw{display:flex;gap:10px;align-items:flex-start;padding:9px 0;border-bottom:1px solid #edf1f4;cursor:pointer}.sw input{margin-top:4px;width:18px;height:18px}.sw b{display:block}.sw small{color:#5b6b78}'
    . 'label.f{display:block;font-size:13px;color:#41525f;margin-top:8px}input.t{width:100%;padding:9px;margin-top:3px;border:1px solid #cdd8df;border-radius:8px;font:inherit}.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}'
    . 'button{font:600 14px system-ui;border:0;border-radius:8px;padding:9px 14px;background:#e5eaee;color:#14212b;cursor:pointer;margin:8px 8px 0 0}button.pr{background:#0b3b5c;color:#fff}button.pg{color:#b00020}.pill{display:inline-block;padding:4px 12px;border-radius:99px;font-weight:700;font-size:13px}.pill.on{background:#e3f8e9;color:#146c34}.pill.off{background:#fde8e8;color:#b00020}'
    . 'table{width:100%;border-collapse:collapse;font-size:13.5px}td,th{padding:7px 9px;border-bottom:1px solid #edf1f4;text-align:left}th{background:#f7f9fa}tr.bad td{background:#fff1f1}.tw{overflow-x:auto;max-height:420px;overflow-y:auto}'
    . '#msg{display:none;position:sticky;top:8px;z-index:5;padding:11px 14px;border-radius:10px;font-weight:700}#msg.ok{background:#e3f8e9;color:#146c34}#msg.er{background:#fde8e8;color:#b00020}small{font-size:12px}'
    . '</style></head><body><header><h1>Administração · ' . esc_html($cfg['site']) . '</h1><div><a href="' . esc_url($cfg['u_crm']) . '">← CRM</a><a href="' . esc_url($cfg['u_stats']) . '">Resultados</a><a href="?sair=1">sair</a></div></header><main><div id="msg"></div>'
    . '<div class="card"><h2>Acesso do cliente</h2><p class="s" id="inf"></p><div id="st"></div>'
    . '<div class="g"><label class="f">Usuário do cliente<input class="t" id="cu" autocomplete="off"></label><label class="f">Nova senha (deixe em branco para manter)<input class="t" id="cs" type="password" autocomplete="new-password"></label></div><button class="pr" onclick="salvaCli()">Salvar acesso do cliente</button>'
    . '<button onclick="acao(\'sair_todos\',\'Encerrar todas as sessões abertas? Todos precisarão entrar de novo.\')">Encerrar todas as sessões</button></div>'
    . '<div class="card"><h2>O que o cliente pode fazer</h2><p class="s">Você (administrador) sempre pode tudo. As regras valem no servidor, não só na tela.</p><div id="pm"></div><button class="pr" onclick="salvaPerm()">Salvar permissões</button></div>'
    . '<div class="card"><h2>Valores usados no painel de resultados</h2><p class="s">O cliente só consegue alterar se a permissão acima estiver ligada.</p><div class="g"><label class="f">Aluguel por mês (R$)<input class="t" id="vm" type="number" min="0" step="10"></label><label class="f">Valor médio de uma venda (R$)<input class="t" id="vt" type="number" min="0" step="10"></label><label class="f">Gestor de tráfego pago por mês, na simulação (R$)<input class="t" id="vgp" type="number" min="0" step="50"></label><label class="f">Início do aluguel (data)<input class="t" id="vi" type="date"></label><label class="f">Custo por clique padrão, para palavras sem valor (R$)<input class="t" id="vc" type="number" min="0" step="0.1"></label></div><button class="pr" onclick="salvaVal()">Salvar valores</button></div>'
    . '<div class="card"><h2>Lixeira</h2><p class="s">Contatos apagados pelo cliente ficam aqui até você restaurar ou apagar de vez.</p><div id="lx"></div><button class="pg" onclick="acao(\'esvaziar_lixeira\',\'Apagar de vez tudo o que está na lixeira?\')">Esvaziar lixeira</button></div>'
    . '<div class="card"><h2>Registro de atividades</h2><p class="s">Quem entrou, o que mudou, apagou ou moveu (últimas 300 ações). Tentativas de login com erro aparecem em vermelho.</p><input class="t" id="fa" placeholder="Filtrar por pessoa, ação ou detalhe"><div id="au2" style="margin-top:8px"></div><button onclick="acao(\'limpar_audit\',\'Limpar o registro de atividades?\')">Limpar registro</button></div>'
    . '<div class="card"><h2>Minha conta (administrador)</h2><p class="s">Usuário: <b id="au"></b>. Troque a senha aqui sempre que quiser.</p><div class="g"><label class="f">Nova senha<input class="t" id="as" type="password" autocomplete="new-password"></label><label class="f">Repita a nova senha<input class="t" id="as2" type="password" autocomplete="new-password"></label></div><button class="pr" onclick="salvaAdm()">Alterar minha senha</button></div>'
    . '<div class="card"><h2>Backup</h2><p class="s">Baixe todos os contatos (inclui os da lixeira) em CSV.</p><button class="pr" onclick="backup()">Baixar backup (CSV)</button></div>'
    . '</main><script>var C=' . $j . ';' . bap_crm_admin_js() . '</script></body></html>';
}
function bap_crm_admin_js() {
    return <<<'JS'
var $=function(i){return document.getElementById(i)},H={"X-WP-Nonce":C.nonce,"Content-Type":"application/json"},A={};
var R=function(v){return "R$ "+Number(v||0).toLocaleString("pt-BR",{minimumFractionDigits:2,maximumFractionDigits:2})};
function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
var PM=[["acesso","Acesso ativo","Desligue para suspender o acesso do cliente (ex.: aluguel em atraso). Você continua entrando normalmente."],
["stats","Ver o painel de resultados","Mostra ou esconde a página de resultados e ROI."],
["criar","Cadastrar contatos","Permite criar contatos manualmente."],
["editar","Editar dados dos contatos","Nome, telefone, tags, observações, prioridade e retorno."],
["mover","Mover contatos entre etapas","Arrastar ou trocar a etapa do funil."],
["fechar","Marcar vendas como fechadas","Cada venda fechada vira evento no Google Analytics."],
["reabrir","Alterar ou reabrir vendas já fechadas","Deixe desligado para o cliente não mexer em vendas registradas."],
["apagar","Apagar contatos (vão para a lixeira)","Nada é perdido: só você restaura ou apaga de vez."],
["exportar","Exportar lista em CSV","Baixar os contatos filtrados."],
["valores","Editar valores do painel","Aluguel, valor médio da venda e custo por clique por palavra."]];
var AC={entrou:"Entrou",saiu:"Saiu",login_falhou:"Tentativa de login falhou",valores:"Valores do painel"};
function msg(t,ok){var e=$("msg");e.textContent=t;e.className=ok===false?"er":"ok";e.style.display="block";clearTimeout(msg.t);msg.t=setTimeout(function(){e.style.display="none"},6000)}
function post(b){return fetch(C.adm,{method:"POST",headers:H,body:JSON.stringify(b)}).then(function(r){return r.json()}).then(function(d){if(d&&d.code&&!d.ok){msg(d.message||"Não foi possível salvar.",false);return null}msg(d.msg||"Salvo.");return d})}
function carregar(){return fetch(C.adm,{headers:H}).then(function(r){return r.json()}).then(function(d){A=d;desenhar()})}
function desenhar(){var p=A.perm||{},c=A.cfg||{};
 $("pm").innerHTML=PM.map(function(x){return'<label class="sw"><input type="checkbox" data-k="'+x[0]+'"'+(p[x[0]]?" checked":"")+'><span><b>'+x[1]+'</b><small>'+x[2]+'</small></span></label>'}).join("");
 $("st").innerHTML=p.acesso?'<span class="pill on">Acesso do cliente ATIVO</span>':'<span class="pill off">Acesso do cliente SUSPENSO</span>';
 $("cu").value=A.cliente||"";$("au").textContent=A.admin||"admin";
 $("vm").value=+c.mensalidade||"";$("vt").value=+c.ticket||"";$("vi").value=c.inicio||"";$("vgp").value=c.gestor!=null?+c.gestor:1000;$("vc").value=+c.cpc_padrao||"";
 $("inf").innerHTML='Versão do plugin <b>'+esc(A.versao)+'</b> · '+A.total+' contatos no CRM · envio de vendas ao Analytics: <b>'+(A.mp?"ligado":"desligado")+'</b>';
 var lx=A.lixeira||[];$("lx").innerHTML=lx.length?'<div class="tw"><table><tr><th>Contato</th><th>Telefone</th><th>Etapa antes</th><th>Valor</th><th>Apagado em</th><th></th></tr>'+lx.map(function(x){return'<tr><td>'+esc(x.nome||"(sem nome)")+'</td><td>'+esc(x.telefone)+'</td><td>'+esc(x.etapa_ant)+'</td><td>'+(+x.valor?R(x.valor):"")+'</td><td>'+esc((x.atualizado||"").slice(0,16))+'</td><td><button onclick="rest('+x.id+')">Restaurar</button> <button class="pg" onclick="defin('+x.id+')">Apagar de vez</button></td></tr>'}).join("")+'</table></div>':'<p class="s">A lixeira está vazia.</p>';
 var q=($("fa").value||"").toLowerCase(),au=(A.audit||[]).filter(function(x){return !q||(x.u+" "+x.a+" "+x.d+" "+x.p).toLowerCase().indexOf(q)>=0});
 $("au2").innerHTML=au.length?'<div class="tw"><table><tr><th>Quando</th><th>Quem</th><th>Ação</th><th>Detalhe</th><th>IP</th></tr>'+au.map(function(x){return'<tr class="'+(x.a==="login_falhou"?"bad":"")+'"><td>'+esc((x.t||"").slice(5,16))+'</td><td>'+esc(x.u)+' <small>('+esc(x.p||"-")+')</small></td><td>'+esc(AC[x.a]||x.a)+'</td><td>'+esc(x.d)+'</td><td><small>'+esc(x.ip)+'</small></td></tr>'}).join("")+'</table></div>':'<p class="s">Nada registrado ainda.</p>'}
function rest(id){fetch(C.rest,{method:"POST",headers:H,body:JSON.stringify({id:id})}).then(function(){msg("Contato restaurado.");carregar()})}
function defin(id){if(confirm("Apagar de vez? Não dá para desfazer."))fetch(C.del,{method:"POST",headers:H,body:JSON.stringify({id:id,definitivo:true})}).then(function(){msg("Apagado.");carregar()})}
function salvaPerm(){var p={};[].slice.call(document.querySelectorAll("#pm input")).forEach(function(i){p[i.getAttribute("data-k")]=i.checked});if(!p.acesso&&!confirm("Isso suspende o acesso do cliente ao CRM e aos resultados. Continuar?"))return;post({perm:p}).then(carregar)}
function salvaCli(){var b={cliente_usuario:$("cu").value.trim()};if($("cs").value)b.cliente_senha=$("cs").value;post(b).then(function(d){if(d){$("cs").value="";carregar()}})}
function salvaAdm(){var a=$("as").value,b=$("as2").value;if(a!==b){msg("As senhas não conferem.",false);return}if(a.length<8){msg("Use ao menos 8 caracteres.",false);return}post({admin_senha:a}).then(function(d){if(d){$("as").value="";$("as2").value=""}})}
function salvaVal(){post({cfg:{mensalidade:+$("vm").value||0,ticket:+$("vt").value||0,cpc_padrao:+$("vc").value||0,gestor:+$("vgp").value||0,inicio:$("vi").value||""}}).then(carregar)}
function acao(a,t){if(t&&!confirm(t))return;post({acao:a}).then(carregar)}
function backup(){fetch(C.api,{headers:H}).then(function(r){return r.json()}).then(function(d){var q=function(s){return'"'+String(s==null?"":s).replace(/"/g,'""')+'"'},h=["id","criado","nome","telefone","email","servico","etapa","prioridade","origem","canal","tags","valor","proximo","motivo","pagina","notas"];
 var l=[h.join(";")].concat((d.leads||[]).map(function(x){return h.map(function(k){return q(x[k])}).join(";")}));var a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["﻿"+l.join("\n")],{type:"text/csv;charset=utf-8"}));a.download="backup-crm-"+(d.agora||"").slice(0,10)+".csv";a.click()})}
$("fa").oninput=desenhar;carregar();
JS;
}
// ---------------------------------------------------------------------------------------------
// 15. /stats: painel de resultados para o cliente (visitas, cliques, contatos, vendas, palavras-chave, simulador)
// ---------------------------------------------------------------------------------------------
function bap_stats_pagina($cfg) {
    $css = <<<'CSS'
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:#f1f5f8;color:#14212b}a{color:inherit}
.top{background:linear-gradient(135deg,#0b3b5c,#0f5e8c);color:#fff;padding:22px 18px}.top .in{max-width:1200px;margin:0 auto;display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap}
.top h1{margin:0;font-size:24px}.top p{margin:4px 0 0;color:#cfe8fb}.ctl input[type=date]{font:inherit;border:0;border-radius:9px;padding:8px 10px}.bk{color:#cfe8fb;text-decoration:none;font-size:14px;margin-right:10px;border:1px solid rgba(255,255,255,.35);padding:8px 12px;border-radius:9px}.bk:hover{background:rgba(255,255,255,.12)}.ctl select,.ctl button{font:inherit;border:0;border-radius:9px;padding:9px 13px;margin-left:6px;cursor:pointer}.ctl button{background:#25d366;color:#fff;font-weight:800}
main{max-width:1200px;margin:0 auto;padding:16px}.kp{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}.k{background:#fff;border-radius:14px;padding:15px;box-shadow:0 1px 3px rgba(0,0,0,.07)}
.k b{display:block;font-size:27px;line-height:1.1;color:#0b3b5c}.k span{color:#5b6b78;font-size:13px}.k.g b{color:#128c4a}.k.o b{color:#d97706}
.g2{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px;margin-top:14px;align-items:start}.card{background:#fff;border-radius:14px;padding:16px;box-shadow:0 1px 3px rgba(0,0,0,.07)}
.card h2{margin:0 0 4px;font-size:16px}.card p.s{margin:0 0 10px;color:#5b6b78;font-size:13px}table{width:100%;border-collapse:collapse;font-size:13.5px}td,th{padding:7px 6px;border-bottom:1px solid #eef2f5;text-align:left}th{color:#5b6b78;font-weight:600;font-size:12px}td.n,th.n{text-align:right}
.bar{height:9px;border-radius:5px;background:#e3edf3;overflow:hidden}.bar i{display:block;height:100%;background:linear-gradient(90deg,#0f5e8c,#25d366)}.fn{display:flex;align-items:center;gap:10px;margin:8px 0;font-size:14px}.fn .l{width:130px;flex:none}.fn .bar{flex:1;height:22px;border-radius:7px}.fn .v{width:60px;text-align:right;font-weight:700}
.sim label{display:block;margin:10px 0 2px;font-size:13px;color:#41525f}.sim input[type=range]{width:100%}.sim .out{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin-top:12px}.sim .out div{background:#f1f7fb;border-radius:10px;padding:10px}.sim .out b{display:block;font-size:20px;color:#0b3b5c}
svg text{font:11px system-ui;fill:#5b6b78}.roi h2{font-size:18px}.roi .rg{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;margin-top:10px}.roi .bx{border-radius:12px;padding:14px;background:#f1f7fb}.roi .bx.v{background:#e8f8ee}.roi .bx.p{background:#fff4e5}
.roi .bx h3{margin:0 0 6px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:#41525f}.roi .bx b{display:block;font-size:26px;color:#0b3b5c}.roi .bx.v b{color:#128c4a}.roi .bx.p b{color:#b45309}.roi .bx small{display:block;color:#5b6b78;margin-top:4px}
.aj{margin-top:12px;background:#f1f7fb;border-radius:12px;padding:10px 14px}.aj summary{cursor:pointer;font-weight:700;color:#0b3b5c}.ajg{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:10px 0;align-items:end}.ajg label{font-size:13px;color:#41525f;display:block}.ajg input{display:block;width:100%;margin-top:4px;padding:8px;border:1px solid #c9d6df;border-radius:8px;font:inherit}.ajg button{padding:10px;border:0;border-radius:8px;background:#0b3b5c;color:#fff;font-weight:700;cursor:pointer}.aj small{color:#5b6b78}.roi .eco{margin-top:12px;padding:12px 14px;border-radius:12px;background:#0b3b5c;color:#fff;font-size:15px}.roi .eco b{color:#7dffb0}.roi label{font-size:13px;color:#41525f}.roi input[type=range]{width:100%}.foot{text-align:center;color:#7b8b98;font-size:12.5px;margin:22px 0}.pill{display:inline-block;background:#e3f8e9;color:#146c34;border-radius:6px;padding:1px 7px;font-size:12px}
.sm2 .sg{display:grid;grid-template-columns:minmax(250px,1fr) 2fr;gap:22px}.sm2 label{display:block;margin:10px 0 2px;font-size:13px;color:#41525f}.sm2 input[type=range]{width:100%}.cmp{width:100%;border-collapse:collapse}.cmp th,.cmp td{padding:9px 10px;border-bottom:1px solid #edf1f4;text-align:right}.cmp th:first-child,.cmp td:first-child{text-align:left;color:#41525f}.cmp th{background:#f7f9fa;font-size:13px}.cmp td.w{background:#e8f8ee;font-weight:700;color:#128c4a}.cmp td.l{color:#b45309}.cmp tr.t td{font-weight:800;font-size:16px}
.si .gr{display:block;margin-top:14px;padding-top:8px;border-top:1px solid #e3e8ec;color:#0b3b5c}.si .gr:first-child{margin-top:0;border-top:0;padding-top:0}.duo{display:grid;grid-template-columns:1fr 1fr;gap:12px}.duo h3{margin:0 0 6px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:#41525f;text-align:center}.duo .fs{min-width:0}.duo .fs b{font-size:19px}@media(max-width:600px){.duo{grid-template-columns:1fr}}.tabs{display:flex;gap:8px;margin-bottom:12px}.tabs button{flex:1;padding:11px;border:0;border-radius:10px;background:#e8eef2;font:700 14px system-ui;cursor:pointer;color:#41525f}.tabs button.on{background:#0b3b5c;color:#fff}
.fu{display:flex;flex-direction:column;align-items:center;gap:2px}.fs{border-radius:10px;padding:11px 14px;color:#fff;text-align:center;min-width:170px}.fs b{display:block;font-size:22px;line-height:1.15}.fs span{font-size:12.5px;opacity:.92}.fc{font-size:12px;color:#5b6b78;margin:1px 0}
.rg2{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin-top:14px}.rg2 .bx{border-radius:12px;padding:13px;background:#f1f7fb}.rg2 .bx.v{background:#e8f8ee}.rg2 .bx.p{background:#fff4e5}.rg2 .bx h3{margin:0 0 4px;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#41525f}.rg2 .bx b{display:block;font-size:24px;color:#0b3b5c}.rg2 .bx.v b{color:#128c4a}.rg2 .bx.p b{color:#b45309}.rg2 .bx.n b{color:#b00020}.rg2 .bx small{display:block;color:#5b6b78;margin-top:3px}
.rs{margin-top:12px;padding:13px 15px;border-radius:12px;background:#0b3b5c;color:#fff}.rs b{color:#7dffb0}.rs.al{background:#fff4e5;color:#7a4a05}.rs.al b{color:#b45309}.kci{width:84px;padding:6px;border:1px solid #cdd8df;border-radius:7px;font:inherit;text-align:right}.fon{font-size:11.5px;color:#7b8a96;display:block}.twx{overflow-x:auto}
@media(max-width:780px){.sm2 .sg{grid-template-columns:1fr}}
@page{size:A4;margin:9mm}
@media print{*{-webkit-print-color-adjust:exact;print-color-adjust:exact}html,body{background:#fff;font-size:12px}.ctl,#ag,.tabs,.aj,.si,.ajg,#pc{display:none!important}
.top{padding:12px 16px;border-radius:10px}.top h1{font-size:20px}main{max-width:none;padding:10px 0}.card,.k{box-shadow:none;border:1px solid #dfe6ec}.card,.k,.rs,.bx,.fu,svg,tr,.duo{break-inside:avoid;page-break-inside:avoid}
.kp{grid-template-columns:repeat(4,1fr);gap:8px}.k{padding:10px}.k b{font-size:21px}.g2{grid-template-columns:1fr 1fr;gap:10px}.sm2 .sg{grid-template-columns:1fr}#s2{display:block!important;break-before:page;page-break-before:always}#s1{display:block!important}.twx{overflow:visible}.kci{border:0;background:none;padding:0;width:auto;font:inherit;text-align:right}td,th{padding:5px 5px}table{font-size:11.5px}.fs{min-width:0}.foot{margin-top:10px;color:#5b6b78;font-size:11px}h2,h3{break-after:avoid;page-break-after:avoid}}
CSS;
    $js = <<<'JS'
var $=function(i){return document.getElementById(i)},R=function(v){return "R$ "+Number(v||0).toLocaleString("pt-BR",{minimumFractionDigits:2,maximumFractionDigits:2})},N=function(v){return Number(v||0).toLocaleString("pt-BR")};
function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
var OR={google:"Google (busca orgânica)",google_ads:"Google Ads",outras_buscas:"Bing e outras buscas",redes:"Redes sociais",direto:"Acesso direto",outros_sites:"Outros sites",indicacao:"Indicação",manual:"Registro manual",outro:"Outros","":"Não identificada"};
var D=null;
function path(u){try{return new URL(u,"http://x").pathname}catch(e){return u||"/"}}
function dia(s){return String(s).slice(0,10)}
function iso(d){return d.toISOString().slice(0,10)}
function brd(i){return i.slice(8,10)+"/"+i.slice(5,7)+"/"+i.slice(0,4)}
function periodo(){var v=$("per").value,hoje=iso(new Date()),ini=D&&D.cfg&&D.cfg.inicio,de,ate=hoje;
 if(v==="custom"){de=$("de").value||ini||iso(new Date(Date.now()-29*864e5));ate=$("ate").value||hoje}
 else if(v==="ini"&&ini){de=ini}
 else if(v==="24h")return{dias:ds(2),n:1,txt:"últimas 24 horas",h24:true}
 else{var n0=+v||30;return{dias:ds(n0),n:n0,txt:"últimos "+n0+" dias"}}
 if(de>ate){var t=de;de=ate;ate=t}
 var o=[],d=new Date(de+"T12:00:00Z"),e=new Date(ate+"T12:00:00Z");while(d<=e&&o.length<800){o.push(iso(d));d=new Date(d.getTime()+864e5)}
 return{dias:o,n:o.length,txt:brd(o[0])+" a "+brd(o[o.length-1])+" ("+o.length+" dias)"}}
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
function agora(){fetch(C.dados.replace("stats-dados","stats-agora")+(C.dados.indexOf("?")>-1?"&":"?")+"_="+Date.now(),{headers:{"X-WP-Nonce":C.nonce},cache:"no-store"}).then(function(r){return r.json()}).then(function(d){var n=+d.agora||0,pg=Object.keys(d.paginas||{}).map(function(k){return k+" ("+d.paginas[k]+")"}).join(" · ");$("ag").innerHTML='<span style="width:10px;height:10px;border-radius:50%;background:'+(n?"#16a34a":"#94a3b8")+(n?";box-shadow:0 0 0 4px #bbf7d0":"")+'"></span><b style="font-size:18px">'+n+'</b><span>'+(n===1?"pessoa":"pessoas")+' no site agora</span>'+(pg?'<span style="color:#5b6b78;font-size:13px">· vendo: '+pg.replace(/&/g,"&amp;").replace(/</g,"&lt;")+'</span>':'')+'<span style="margin-left:auto;color:#94a3b8;font-size:12px">atualiza sozinho</span>'}).catch(function(){})}
function carregar(){agora();return fetch(C.dados+(C.dados.indexOf("?")>-1?"&":"?")+"_="+Date.now(),{headers:{"X-WP-Nonce":C.nonce},cache:"no-store"}).then(function(r){return r.json()}).then(function(d){D=d;$("emp").textContent=d.cfg.empresa;$("sub").textContent=(d.cfg.servico?d.cfg.servico.charAt(0).toUpperCase()+d.cfg.servico.slice(1)+(d.cfg.cidade?" em "+d.cfg.cidade:""):"")+" · resultados do site";document.title="Resultados · "+d.cfg.empresa;desenhar()})}
function desenhar(){var pp=periodo(),n=pp.n,dias=pp.dias,lim=dias[0],fim=dias[dias.length-1],V=(D.visitas&&D.visitas.dias)||{},L=D.leads||[],S=D.snap||{},H24=null,cut24=0;
 if(pp.h24){var GH={};(((D.snap||{}).ga||{}).horas||[]).forEach(function(x){GH[x.h]=+x.sessoes||0});var HV=(D.visitas&&D.visitas.horas)||{},ag=new Date(String(D.agora).replace(" ","T")),pd=function(x){return(x<10?"0":"")+x};cut24=ag.getTime()-864e5;H24=[];for(var hi=23;hi>=0;hi--){var tu=new Date(Date.now()-hi*36e5),tl2=new Date(ag.getTime()-hi*36e5);var kk=tl2.getFullYear()+pd(tl2.getMonth()+1)+pd(tl2.getDate())+pd(tl2.getHours());H24.push({v:Math.max(+HV[tu.toISOString().slice(0,13).replace("T"," ")]||0,+GH[kk]||0),k:tl2.getFullYear()+"-"+pd(tl2.getMonth()+1)+"-"+pd(tl2.getDate())+" "+pd(tl2.getHours()),l:pd(tl2.getHours())+"h"})}}
 $("pt").textContent="Período: "+pp.txt+(H24?" · visitas por hora (contador do site + Google Analytics, o maior valor de cada hora)":" · visitas guardadas apenas a partir de quando o contador foi instalado.");$("oi").style.display=D.cfg.inicio?"":"none";
 var lp=L.filter(function(x){if(H24)return new Date(String(x.criado).replace(" ","T")).getTime()>=cut24;return dia(x.criado)>=lim&&dia(x.criado)<=fim}),cont=lp.filter(function(x){return x.canal==="whatsapp"||x.canal==="telefone"||x.canal==="formulario"}),wa=lp.filter(function(x){return x.canal==="whatsapp"}).length,tl=lp.filter(function(x){return x.canal==="telefone"}).length,fo=lp.filter(function(x){return x.canal==="formulario"}).length;
 var leads=lp.filter(function(x){return x.etapa!=="clique"}),fe=lp.filter(function(x){return x.etapa==="fechado"}),orc=lp.filter(function(x){return x.etapa==="orcamento"||x.etapa==="agendado"||x.etapa==="fechado"}),cto=lp.filter(function(x){return ["contatado","orcamento","agendado","fechado"].indexOf(x.etapa)>=0}),rec=fe.reduce(function(a,x){return a+ +x.valor},0);
 var vis=H24?H24.reduce(function(a,h){return a+h.v},0):dias.reduce(function(a,d){return a+(+V[d]||0)},0),mens=+(D.cfg.mensalidade||0)*n/30,ret=mens?rec/mens:0,tx=vis?cont.length/vis*100:0;
 var GS=S.gsc||{},gc=0,gi=0;if(H24&&GS.hora){GS.hora.forEach(function(h){if(new Date(h.h).getTime()>=Date.now()-864e5){gc+=h.cliques;gi+=h.impressoes}})}else{(GS.dia||[]).forEach(function(r){if(r.date>=lim&&r.date<=fim){gc+=r.cliques;gi+=r.impressoes}})}
 $("kp").innerHTML=[["",N(vis),"Visitas no site"],["",N(gc),"Cliques vindos do Google"],["",N(gi),"Vezes que apareceu no Google"],["g",N(wa),"Cliques no WhatsApp"],["g",N(tl),"Cliques no telefone"],["",N(fo),"Pedidos de orçamento (formulário)"],["g",N(cont.length),"Contatos recebidos (cliques + pedidos)"],["g",N(cto.length),"Atendidos (você confirmou no CRM)"],["",tx.toFixed(1).replace(".",",")+"%","Visitas que viraram contato"],["o",N(fe.length),"Vendas fechadas"],["o",R(rec),"Receita das vendas"]].concat(mens?[["o",ret.toFixed(1).replace(".",",")+"x","Retorno sobre o investimento"]]:[]).map(function(k){return'<div class="k '+k[0]+'"><b>'+k[1]+'</b><span>'+k[2]+'</span></div>'}).join("")+'<p class="s" style="grid-column:1/-1;margin:2px 0 0;color:#5b6b78;font-size:13px">O site mede sozinho os <b>cliques</b> (WhatsApp e telefone) e os <b>pedidos de orçamento</b>. Um clique mostra interesse, mas não garante que a pessoa falou com você. Por isso <b>Atendidos</b> só conta os contatos que você moveu no CRM para "Contatado" ou além.</p>';
 var gd=H24?H24.map(function(h){return h.l}):dias,cd=H24?H24.map(function(h){return cont.filter(function(x){return String(x.criado).slice(0,13)===h.k}).length}):dias.map(function(d){return cont.filter(function(x){return dia(x.criado)===d}).length});
 $("g1").innerHTML=linha(H24?H24.map(function(h){return h.v}):dias.map(function(d){return +V[d]||0}),gd,"#0f5e8c");$("g2").innerHTML=barras(cd,gd,"#25d366");
 $("fn").innerHTML=funil([{t:N(vis),l:"visitas no site",c:"#0f5e8c",n:vis?fmt1(cont.length/vis*100)+"% viraram contato":""},
  {t:N(cont.length),l:"contatos · WhatsApp "+wa+" · telefone "+tl+" · formulário "+fo,c:"#128c4a",n:cont.length?fmt1(cto.length/cont.length*100)+"% foram atendidos":""},
  {t:N(cto.length),l:"atendidos",c:"#0d9488",n:cto.length?fmt1(orc.length/cto.length*100)+"% receberam orçamento":""},
  {t:N(orc.length),l:"orçamentos enviados",c:"#d97706",n:orc.length?fmt1(fe.length/orc.length*100)+"% fecharam":""},
  {t:N(fe.length),l:"vendas fechadas",c:"#ea580c",n:fe.length?"valor médio "+R(rec/fe.length):""},
  {t:R(rec),l:"em vendas",c:"#7c3aed"}]);
 var ga=S.ga||{},canais=ga.canais||{},ct=Object.keys(canais).map(function(k){return[k,canais[k]]}).sort(function(a,b){return b[1]-a[1]}),tt=ct.reduce(function(a,x){return a+x[1]},0)||1;
 $("or").innerHTML=ct.length?ct.map(function(x){return'<div class="fn"><div class="l" style="width:170px">'+esc(({"Organic Search":"Busca orgânica (Google/Bing)","Direct":"Acesso direto","Paid Search":"Anúncios pagos","Organic Social":"Redes sociais","Referral":"Outros sites","Unassigned":"Não identificado"})[x[0]]||x[0])+'</div><div class="bar"><i style="width:'+(x[1]/tt*100)+'%"></i></div><div class="v">'+Math.round(x[1]/tt*100)+'%</div></div>'}).join("")+'<p class="s">Fonte: Google Analytics, últimos '+(ga.periodo_dias||28)+' dias.</p>':
  (function(){var o=agr(lp,function(x){return OR[x.origem]||x.origem||"Não identificada"});return o.length?o.map(function(x){return'<div class="fn"><div class="l" style="width:170px">'+esc(x[0])+'</div><div class="bar"><i style="width:'+(x[1]/lp.length*100)+'%"></i></div><div class="v">'+x[1]+'</div></div>'}).join(""):"<p class=s>Aguardando os primeiros contatos.</p>"})();
 var tm=wa+tl+fo,brs=function(it,mx){return it.map(function(x){return'<div class="fn"><div class="l" style="width:150px">'+x[0]+'</div><div class="bar"><i style="width:'+(mx?x[1]/mx*100:0)+'%;'+(x[2]?'background:'+x[2]:'')+'"></i></div><div class="v">'+x[1]+'</div></div>'}).join("")};
 $("cc").innerHTML=tm?brs([["WhatsApp",wa,"#25d366"],["Telefone",tl,"#0f5e8c"],["Formulário de orçamento",fo,"#d97706"]],Math.max(wa,tl,fo,1)):"<p class=s>Aguardando os primeiros contatos.</p>";
 var dn=["Domingo","Segunda","Terça","Quarta","Quinta","Sexta","Sábado"],dc=[0,0,0,0,0,0,0],pc=[0,0,0,0],pn=["Manhã (6h–12h)","Tarde (12h–18h)","Noite (18h–24h)","Madrugada (0h–6h)"];
 cont.forEach(function(x){var t=new Date(String(x.criado).replace(" ","T"));if(isNaN(t))return;dc[t.getDay()]++;var h=t.getHours();pc[h<6?3:h<12?0:h<18?1:2]++});
 var md=Math.max.apply(null,dc),mp=Math.max.apply(null,pc);
 $("dh").innerHTML=tm?brs(dn.map(function(d,i){return[d,dc[i],dc[i]===md?"#128c4a":""]}),md)+'<div style="height:8px"></div>'+brs(pn.map(function(d,i){return[d,pc[i],pc[i]===mp?"#d97706":""]}),mp)+'<p class="s" style="margin-top:6px">Mais contatos: <b>'+dn[dc.indexOf(md)]+'</b> e <b>'+pn[pc.indexOf(mp)].split(" (")[0].toLowerCase()+'</b>.</p>':"<p class=s>Aguardando os primeiros contatos.</p>";
 var g=S.gsc||{},q=(g.queries||[]).slice(0,12);
 $("kw").innerHTML=tab(["Palavra pesquisada no Google","Cliques","Aparições","Posição"],q.map(function(x){return[esc(x.query),N(x.cliques),N(x.impressoes),String(x.posicao).replace(".",",")]}))+'<p class="s" style="margin-top:8px">Fonte: Google Search Console, últimos 90 dias.</p>';
 var pq={};(g.pagina_query||[]).forEach(function(x){var p=path(x.page);(pq[p]=pq[p]||[]).push(x)});
 var pg=agr(lp.filter(function(x){return x.pagina||x.pagina_entrada}),function(x){return x.pagina_entrada||path(x.pagina)}).slice(0,8),vp={};fe.forEach(function(x){var k=x.pagina_entrada||path(x.pagina);vp[k]=(vp[k]||0)+ +x.valor});
 $("cl").innerHTML=tab(["Página que gerou contato","Contatos","Vendas (R$)","Palavras que levam a ela"],pg.map(function(x){var ws=(pq[x[0]]||[]).sort(function(a,b){return b.cliques-a.cliques}).slice(0,3).map(function(w){return esc(w.query)}).join(", ");return[esc(x[0]),x[1],vp[x[0]]?R(vp[x[0]]):"—",'<span style="font-size:12.5px;color:#41525f">'+(ws||"—")+'</span>']}));
 var po=agr(fe,function(x){return OR[x.origem]||x.origem||"Não identificada"}),vo={};fe.forEach(function(x){var k=OR[x.origem]||x.origem||"Não identificada";vo[k]=(vo[k]||0)+ +x.valor});
 $("vd").innerHTML=tab(["Origem das vendas","Vendas","Receita"],po.map(function(x){return[esc(x[0]),x[1],R(vo[x[0]])]}));
 var tk=fe.length?rec/fe.length:(+D.cfg.ticket||250),tc=cont.length&&vis?cont.length/vis:0.03,tf=cto.length?fe.length/Math.max(cto.length,1):0.3;
 $("st").max=Math.max(3000,Math.round(tk*2));$("sv").value=Math.round(n===30?vis:vis/n*30)||300;$("sc").value=(tc*100).toFixed(1);$("sf").value=Math.round(tf*100)||30;$("st").value=Math.round(tk);$("sk").value=Math.max(1,Math.round(cpcMed()*2)/2);var f30=30/n,r30={v:vis*f30,wa:wa*f30,tl:tl*f30,fo:fo*f30,x:fe.length*f30};window._real=r30;
 var c30=r30.wa+r30.tl+r30.fo,ps0=r30.v>0&&c30>0?Math.min(40,Math.max(0.5,Math.round(c30/r30.v*200)/2)):1,pv0=c30>0?Math.min(90,Math.max(5,Math.round(r30.x/c30*100/5)*5)):30;r30.rec=rec*f30;r30.tk=tk;
 var v0=Math.max(10,Math.round(r30.v/10)*10);$("sv1").max=Math.max(2000,v0*3);$("sv1").value=v0;$("sp1").value=ps0;$("sy").value=pv0;$("sq").max=Math.max(3000,Math.round(tk*2));$("sq").value=Math.round(tk);
 var m0=+(D.cfg.mensalidade||0);$("sm1").max=Math.max(5000,m0*3);$("sm1").value=m0;$("sz").value=Math.max(1,Math.round(cpcMed()*2)/2);var gs0=D.cfg.gestor!=null?+D.cfg.gestor:1000;$("sg").value=gs0;$("sh").value=gs0;PARES.forEach(function(q){var x=$(q[0]),y=$(q[1]);y.min=x.min;y.max=x.max;y.step=x.step;y.value=x.value});sim1();sim();kc(n,tc);
roi();
 $("fim").textContent="Atualizado em "+D.agora.replace(" "," às ")+" · dados do próprio site, Google Analytics e Google Search Console";}
function roi(){if(!P.valores){$("roi").innerHTML="";return}var mens=+(D.cfg.mensalidade||0);
 $("roi").innerHTML='<details class="aj"'+(mens?'':' open')+'><summary>Ajustar valores</summary><div class="ajg"><label>Aluguel do site por mês (R$)<input id="ajm" type="number" min="0" step="10" value="'+mens+'"></label><label>Valor médio de uma venda (R$)<input id="ajt" type="number" min="0" step="10" value="'+(+D.cfg.ticket||"")+'"></label><label>Gestor de tráfego pago por mês, na simulação (R$)<input id="ajg" type="number" min="0" step="50" value="'+(D.cfg.gestor!=null?+D.cfg.gestor:1000)+'"></label><label>Início do aluguel (data)<input id="ajd" type="date" value="'+(D.cfg.inicio||"")+'"></label><button id="ajs">Salvar</button><span id="ajo"></span></div><small>Visitas, contatos e vendas vêm do Google Analytics e do CRM e não podem ser editados. O custo por clique de cada palavra se edita na tabela "Quanto custaria cada palavra no Google Ads".</small></details>';
 $("ajs").onclick=function(){$("ajo").textContent="Salvando...";salvaCfg({mensalidade:+$("ajm").value||0,ticket:+$("ajt").value||0,gestor:+$("ajg").value||0,inicio:$("ajd").value||""})}}
var P=C.perm||{},fmt1=function(x){return (Math.round(x*10)/10).toString().replace(".",",")};
function cpcBase(){return +(D.cfg.cpc_padrao||(D.snap||{}).cpc||5)}
function cpcKw(q){var o=+((D.cfg.cpc_kw||{})[q]||0);if(o>0)return o;var e=((D.snap||{}).cpc_kw||{})[q];return e&&+e.cpc>0?+e.cpc:cpcBase()}
function srcKw(q){if(+((D.cfg.cpc_kw||{})[q]||0)>0)return"ajustado por você";var e=((D.snap||{}).cpc_kw||{})[q];return e?(e.fonte==="google_ads"?"dado do Google Ads":"estimado"):"valor padrão"}
function cpcMed(){var q=(((D.snap||{}).gsc||{}).queries||[]).slice(0,25),c=0,t=0,n=0,u=0;q.forEach(function(x){var tem=+((D.cfg.cpc_kw||{})[x.query]||0)>0||(((D.snap||{}).cpc_kw||{})[x.query]);if(tem){c+=x.cliques;t+=x.cliques*cpcKw(x.query);n++;u+=cpcKw(x.query)}});return c?t/c:(n?u/n:cpcBase())}
function salvaCfg(b){return fetch(C.salvar,{method:"POST",headers:{"X-WP-Nonce":C.nonce,"Content-Type":"application/json"},body:JSON.stringify(b)}).then(function(r){return r.json()}).then(function(r){if(r&&r.ok){D.cfg=Object.assign(D.cfg,r.cfg);desenhar()}else alert((r&&r.message)||"Não foi possível salvar.")})}
function reais(tc){var real={},T=(D.visitas||{}).termos||{};(((D.snap||{}).gsc||{}).queries||[]).forEach(function(x){if(x.cliques>0)real[x.query]={q:x.query,n:x.cliques,o:"Google (busca natural)"}});
 Object.keys(T).forEach(function(m){Object.keys(T[m]).forEach(function(t){var o=real[t]||(real[t]={q:t,n:0,o:"Anúncio / link com palavra"});o.n+=T[m][t];if(o.o.indexOf("Anúncio")<0)o.o+=" + anúncio"})});
 var L=Object.keys(real).map(function(k){return real[k]}).sort(function(a,b){return b.n-a.n}).slice(0,20);
 if(!L.length)return'<div class="rs al"><b>Palavras reais que trouxeram clientes:</b> ainda não há nenhuma registrada. O Google não revela a palavra de quem chegou pela busca natural até ela virar clique no Search Console (hoje são 0 cliques em 90 dias). Quando houver clique, a palavra aparece aqui sozinha. Para anúncios, a palavra é gravada automaticamente se o link do anúncio tiver <code>utm_term={keyword}</code>.</div>';
 var tt=0;var rr=L.map(function(x){var cp=cpcKw(x.q),v=x.n*cp;tt+=v;return'<tr><td>'+esc(x.q)+'</td><td>'+N(x.n)+'</td><td>'+esc(x.o)+'</td><td>'+R(cp)+'</td><td>'+R(v)+'</td></tr>'}).join("");
 return'<h3 style="margin:0 0 6px">Palavras reais que trouxeram visitas</h3><div class="twx"><table class="cmp"><tr><th>Palavra</th><th>Cliques / visitas</th><th>De onde veio</th><th>Custo por clique</th><th>Valor em anúncios</th></tr>'+rr+'<tr class="t"><td>Total</td><td></td><td></td><td></td><td>'+R(tt)+'</td></tr></table></div><p class="s" style="margin:6px 0 16px">Palavras que realmente geraram clique ou visita, ao contrário da lista abaixo, que mostra tudo em que o site apareceu.</p>'}
function kc(n,tc){var q=(((D.snap||{}).gsc||{}).queries||[]).slice(0,15),mens=+(D.cfg.mensalidade||0),rl=reais(tc);if(!q.length){$("kc").innerHTML=rl+'<p class="s">Aguardando os dados do Google Search Console.</p>';return}
 var tcl=0,tcu=0,tct=0;
 var rows=q.map(function(x){var cp=cpcKw(x.query),cu=x.cliques*cp,ct=x.cliques*tc;tcl+=x.cliques;tcu+=cu;tct+=ct;
  return'<tr><td>'+esc(x.query)+'</td><td>'+N(x.cliques)+'</td><td>'+N(x.impressoes||0)+'</td><td>'+String(x.posicao).replace(".",",")+'</td><td>'+(P.valores?'<input class="kci" type="number" min="0" step="0.1" value="'+cp.toFixed(2)+'" data-q="'+esc(x.query)+'">':R(cp))+'<span class="fon">'+srcKw(x.query)+'</span></td><td>'+R(cp*100)+'</td><td>'+R(cu)+'</td><td>'+fmt1(ct)+'</td><td>'+(ct>0.05?R(cu/ct):"—")+'</td></tr>'}).join("");
 var cps=q.map(function(x){return cpcKw(x.query)}),med=tcl?tcu/tcl:cps.reduce(function(a,b){return a+b},0)/cps.length,alug=mens*3;
 $("kc").innerHTML=rl+'<h3 style="margin:0 0 6px">Todas as palavras em que o site apareceu</h3><div class="twx"><table class="cmp"><tr><th>Palavra pesquisada</th><th>Cliques (90 dias)</th><th>Aparições</th><th>Posição</th><th>Custo por clique</th><th>Custo de 100 cliques</th><th>Custo em anúncios</th><th>Contatos estimados</th><th>Custo por contato</th></tr>'+rows
  +'<tr class="t"><td>Total / média das palavras</td><td>'+N(tcl)+'</td><td></td><td></td><td>'+R(med)+' <span class="fon">média</span></td><td>'+R(med*100)+'</td><td>'+R(tcu)+'</td><td>'+fmt1(tct)+'</td><td>'+(tct>0.05?R(tcu/tct):"—")+'</td></tr></table></div>'
  +(tcl?"":'<div class="rs al">Ainda não houve cliques do Google nestas palavras nos últimos 90 dias. Conforme o site subir nas posições, o custo equivalente em anúncios passa a aparecer aqui. O custo por clique de cada palavra já está acima.</div>')
  +(tcl?'<div class="rs">Para trazer esses <b>'+N(tcl)+' cliques</b> com anúncios, você pagaria cerca de <b>'+R(tcu)+'</b> em 90 dias.'+(mens?' O aluguel do site no mesmo período é <b>'+R(alug)+'</b>'+(tcu>alug?', uma economia de <b>'+R(tcu-alug)+'</b> — e os cliques continuam chegando.':'.'):'')+'</div>':'')
  +'<p class="s" style="margin-top:8px">Cliques e posições: Google Search Console. Custo por clique: '+(P.valores?'edite o valor se souber o seu; ':'')+'"estimado" é uma média do mercado para a sua cidade e serviço. Contatos estimados usam a taxa de contato do seu site.</p>';
 [].slice.call(document.querySelectorAll(".kci")).forEach(function(i){i.onchange=function(){var m=Object.assign({},D.cfg.cpc_kw||{});m[this.getAttribute("data-q")]=+this.value||0;salvaCfg({cpc_kw:m})}})}
function funil(it){var w=[100,84,68,56,46,38];return'<div class="fu">'+it.map(function(x,i){return'<div class="fs" style="width:'+w[i]+'%;background:'+x.c+'"><b>'+x.t+'</b><span>'+x.l+'</span></div>'+(i<it.length-1?'<div class="fc">↓ '+x.n+'</div>':'')}).join("")+'</div>'}
var PARES=[["sv1","sv"],["sp1","sc"],["sy","sf"],["sq","st"],["sz","sk"],["sg","sh"],["sm1","sm2"]];function sinc(e){window._tocou=true;var id=e.target.id;PARES.forEach(function(q){if(q[0]===id)$(q[1]).value=$(id).value;else if(q[1]===id)$(q[0]).value=$(id).value});sim1();sim()}
function sim1(){var vs=+$("sv1").value,ps=+$("sp1").value/100,pv=+$("sy").value/100,t=+$("sq").value,cp=+$("sz").value,g=+$("sg").value,m=+$("sm1").value,cl=vs,pw=ps;
 var cs=vs*ps,vds=cs*pv,recs=vds*t,gs=recs-m,rois=m?gs/m*100:null;
 var wa=cl*pw,vd=wa*pv,rec=vd*t,cliq=cl*cp,custo=cliq+g,gan=rec-custo,roi=custo?gan/custo*100:null;
 $("l7").textContent=N(vs);$("l8").textContent=$("sp1").value.replace(".",",")+"%";$("l5").textContent=$("sy").value+"%";$("l3").textContent=R(t);$("l9").textContent=R(m);$("l4").textContent=R(cp);$("l6").textContent=R(g);
 var pc=function(x){return x==null?"—":(x>=0?"+":"")+Math.round(x).toLocaleString("pt-BR")+"%"},sg=function(x){return(x>=0?"+":"")+R(x)};
 var win=gs>=gan?1:-1;
 function lin(nome,a,b,melhor,cl_,fx){var ca_="",cb="";if(melhor||fx){var g_=fx?fx>0:(melhor>0?a.v>=b.v:a.v<=b.v);ca_=g_?"w":"l";cb=g_?"l":"w"}return'<tr'+(cl_?' class="'+cl_+'"':"")+'><td>'+nome+'</td><td class="'+ca_+'">'+a.t+'</td><td class="'+cb+'">'+b.t+'</td></tr>'}
 var o=function(v,t){return{v:v,t:t}},precisa=pw?Math.ceil(cs/pw):0;
 $("s1o").innerHTML='<div class="duo"><div><h3>Seu site</h3>'+funil([{t:N(vs),l:"visitas no site",c:"#0f5e8c",n:fmt1(ps*100)+"% chamam"},{t:fmt1(cs),l:"chamam (WhatsApp, telefone, formulário)",c:"#128c4a",n:fmt1(pv*100)+"% fecham venda"},{t:fmt1(vds),l:"vendas fechadas",c:"#d97706",n:"valor médio "+R(t)},{t:R(recs),l:"em vendas",c:"#7c3aed"}])
 +'</div><div><h3>Anúncios</h3>'+funil([{t:N(cl),l:"cliques · você paga por cada um",c:"#0f5e8c",n:"chegam ao site e "+fmt1(pw*100)+"% chamam"},{t:fmt1(wa),l:"chamam (WhatsApp, telefone, formulário)",c:"#128c4a",n:fmt1(pv*100)+"% fecham venda"},{t:fmt1(vd),l:"vendas fechadas",c:"#d97706",n:"valor médio "+R(t)},{t:R(rec),l:"em vendas",c:"#7c3aed"}])+'</div></div>'
 +'<table class="cmp" style="margin-top:14px"><tr><th></th><th>Seu site<br><small>simulação</small></th><th>Anúncios<br><small>simulação</small></th></tr>'
 +lin("Visitas / cliques",o(null,N(vs)),o(null,N(cl)))
 +lin("Contatos (chamam no WhatsApp, telefone ou formulário)",o(cs,fmt1(cs)),o(wa,fmt1(wa)),1)
 +lin("Vendas fechadas",o(vds,fmt1(vds)),o(vd,fmt1(vd)),1)
 +lin("Receita",o(recs,R(recs)),o(rec,R(rec)),1)
 +lin("Custo dos cliques ("+N(cl)+" × "+R(cp)+")",o(null,"—"),o(cliq,R(cliq)))
 +lin("Gestor de tráfego pago",o(null,"—"),o(g,R(g)))
 +lin("Investimento total",o(m,R(m)),o(custo,R(custo)),-1,"t")
 +lin("Retorno em reais",o(gs,sg(gs)),o(gan,sg(gan)),1,"t")
 +lin("Retorno em %",o(rois,pc(rois)),o(roi,pc(roi)),0,"",win)
 +lin("Custo por contato",o(cs?m/cs:null,cs?R(m/cs):"—"),o(wa?custo/wa:null,wa?R(custo/wa):"—"),-1)
 +lin("Custo por venda",o(vds?m/vds:null,vds?R(m/vds):"—"),o(vd?custo/vd:null,vd?R(custo/vd):"—"),-1)+'</table>'
 +'<div class="rs">Com <b>'+N(vs)+' visitas</b> por mês, o site custa <b>'+R(m)+'</b> e os mesmos <b>'+N(cl)+' cliques</b> nos anúncios custariam <b>'+R(custo)+'</b> ('+R(cliq)+' em cliques + '+R(g)+' do gestor). '+(custo>m?'Diferença a favor do site: <b>'+R(custo-m)+'</b> por mês.':'Neste cenário os anúncios saem <b>'+R(m-custo)+'</b> mais baratos por mês.')+'</div>'
 +'<p class="s" style="margin-top:8px">Nos anúncios você paga por clique, e não por quem chama no WhatsApp: os cliques que não chamam também custam. O valor do gestor é uma estimativa de mercado; ajuste conforme a sua realidade.</p>'}
function abas(a){$("s1").style.display=a===1?"":"none";$("s2").style.display=a===2?"":"none";$("t1").className=a===1?"on":"";$("t2").className=a===2?"on":""}
function sim(){var v=+$("sv").value,c=+$("sc").value/100,f=+$("sf").value/100,t=+$("st").value,mg=1,cp=+$("sk").value,ca=c,m=+$("sm1").value;
 $("lv").textContent=N(v);$("lc").textContent=$("sc").value.replace(".",",")+"%";$("lf").textContent=$("sf").value+"%";$("lt").textContent=R(t);$("lk").textContent=R(cp);$("lm").textContent=R(m);$("lg").textContent=R(+$("sh").value);
 function cen(inv,ct){var vd=ct*f,rc=vd*t,lb=rc*mg,lq=lb-inv;return{ct:ct,vd:vd,rc:rc,lb:lb,inv:inv,lq:lq,roi:inv?lq/inv*100:null,cpc:ct?inv/ct:0,cpv:vd?inv/vd:0,be:t*mg?inv/(t*mg):0}}
 var a=cen(m,v*c),cn=v,b=cen(cn*cp+(+$("sh").value),v*ca),pc=function(x){return x==null?"—":Math.round(x).toLocaleString("pt-BR")+"%"};
 function lin(nome,fa,fb,fm,melhor,cl){var x=fa(a),y=fb(b),ca_="",cb="";if(melhor){var ga=melhor>0?x>=y:x<=y;ca_=ga?"w":"l";cb=ga?"l":"w"}return'<tr'+(cl?' class="'+cl+'"':"")+'><td>'+nome+'</td><td class="'+ca_+'">'+fm(x)+'</td><td class="'+cb+'">'+fm(y)+'</td></tr>'}
 var id=function(o){return o},o1=function(k){return function(o){return o[k]}};
 var fsite=funil([{t:N(v),l:"visitas no site",c:"#0f5e8c",n:fmt1(c*100)+"% viram contato"},{t:fmt1(a.ct),l:"contatos (WhatsApp, telefone, formulário)",c:"#128c4a",n:fmt1(f*100)+"% viram venda"},{t:fmt1(a.vd),l:"vendas fechadas",c:"#d97706",n:"valor médio "+R(t)},{t:R(a.rc),l:"em vendas",c:"#7c3aed"}]),fads=funil([{t:N(v),l:"cliques · você paga por cada um",c:"#0f5e8c",n:fmt1(ca*100)+"% viram contato"},{t:fmt1(b.ct),l:"contatos (WhatsApp, telefone, formulário)",c:"#128c4a",n:fmt1(f*100)+"% viram venda"},{t:fmt1(b.vd),l:"vendas fechadas",c:"#d97706",n:"valor médio "+R(t)},{t:R(b.rc),l:"em vendas",c:"#7c3aed"}]);
 $("so").innerHTML='<div class="duo"><div><h3>Seu site</h3>'+fsite+'</div><div><h3>Anúncios</h3>'+fads+'</div></div><table class="cmp" style="margin-top:14px"><tr><th></th><th>Com o seu site<br><small>aluguel '+R(m)+'/mês</small></th><th>Com anúncios pagos<br><small>mesmo tráfego e mesmas taxas</small></th></tr>'
  +lin("Visitas / cliques",function(){return v},function(){return v},N,0)+lin("Contatos por mês",o1("ct"),o1("ct"),fmt1,1)+lin("Vendas por mês",o1("vd"),o1("vd"),fmt1,1)
  +lin("Receita",o1("rc"),o1("rc"),R,1)+lin("Custo dos cliques",function(){return 0},function(){return cn*cp},R,-1)+lin("Gestor de tráfego pago",function(){return 0},function(){return +$("sh").value},R,-1)+lin("Investimento do mês",o1("inv"),o1("inv"),R,-1)
  +lin("Resultado (receita − investimento)",o1("lq"),o1("lq"),R,1,"t")+lin("Retorno sobre o investimento",function(o){return o.roi},function(o){return o.roi},pc,1)
  +lin("Custo por contato",o1("cpc"),o1("cpc"),R,-1)+lin("Custo por venda",o1("cpv"),o1("cpv"),R,-1)+'</table>'
  +'<div class="rs">Diferença a favor do site: <b>'+R(a.lq-b.lq)+' por mês</b> · <b>'+R((a.lq-b.lq)*12)+' em 12 meses</b>.</div>'
  +(m&&a.be?'<div class="rs al">Para o aluguel se pagar você precisa de cerca de <b>'+fmt1(a.be)+' venda'+(a.be>1.05?"s":"")+' por mês</b> (≈ <b>'+fmt1(f?a.be/f:0)+' contatos</b>). Nesta simulação você faz <b>'+fmt1(a.vd)+'</b> — '+(a.vd>=a.be?"o aluguel se paga e ainda sobra lucro.":"ainda abaixo do ponto de equilíbrio.")+'</div>':'')
  +'<p class="s" style="margin-top:8px">Valores são uma projeção feita com os números ao lado, não uma garantia.</p>'}
$("t1").onclick=function(){abas(1)};$("t2").onclick=function(){abas(2)};PARES.forEach(function(q){$(q[0]).oninput=sinc;$(q[1]).oninput=sinc});$("per").onchange=function(){var c=this.value==="custom";$("pc").style.display=c?"":"none";if(c&&!$("de").value){$("de").value=(D.cfg.inicio||iso(new Date(Date.now()-29*864e5)));$("ate").value=iso(new Date())}desenhar()};$("de").onchange=desenhar;$("ate").onchange=desenhar;$("pr").onclick=function(){window.print()};$("atl").onclick=function(){var b=$("atl"),t0=b.textContent;if(b.disabled)return;b.disabled=true;b.textContent="Atualizando…";window._tocou=false;carregar().then(function(){var h=new Date();b.textContent="✓ Atualizado "+("0"+h.getHours()).slice(-2)+":"+("0"+h.getMinutes()).slice(-2)+":"+("0"+h.getSeconds()).slice(-2)}).catch(function(){b.textContent="Não consegui atualizar. Recarregue a página (Ctrl+F5)."}).then(function(){b.disabled=false;setTimeout(function(){b.textContent=t0},4000)})};carregar();setInterval(agora,20000);setInterval(function(){if(!document.hidden&&!window._tocou)carregar()},60000);
JS;
    $html = '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Resultados</title><style>' . $css . bap_manual_css() . '</style></head><body>'
      . '<div class="top"><div class="in"><div><h1 id="emp">Resultados</h1><p id="sub"></p></div><div class="ctl"><button id="bm" class="bmb" type="button">📖 Manual</button><a class="bk" href="' . esc_url($cfg['u_crm']) . '">← Voltar ao CRM</a>' . ($cfg['papel'] === 'admin' ? '<a class="bk" href="' . esc_url($cfg['u_admin']) . '">⚙ Administração</a>' : '') . '<select id="per"><option value="24h">Últimas 24 horas</option><option value="7">7 dias</option><option value="30" selected>30 dias</option><option value="90">90 dias</option><option value="ini" id="oi">Desde o início do aluguel</option><option value="custom">Personalizado…</option></select><span id="pc" style="display:none"> <input type="date" id="de"> até <input type="date" id="ate"></span><button id="atl">↻ Atualizar</button><button id="pr">Imprimir / PDF</button>'
      . (!empty($cfg['sair']) ? ' <a href="?sair=1" style="color:#cfe8fb;margin-left:10px;font-size:13px">sair</a>' : '') . '</div></div></div><main data-vm>'
      . '<p class="s" id="pt" style="margin:0 0 10px;color:#41525f"></p><div id="ag" style="margin:0 0 12px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;background:#fff;border:1px solid #dbe3ea;border-radius:12px;padding:10px 14px;font-size:14px"><span style="width:10px;height:10px;border-radius:50%;background:#94a3b8"></span><span>Pessoas no site agora: carregando…</span></div><div class="kp" id="kp"></div>'
      . '<div class="g2"><div class="card"><h2>Seu funil em números reais</h2><p class="s">O caminho de quem visitou o site no período escolhido.</p><div id="fn"></div></div><div style="display:grid;gap:14px"><div class="card"><h2>De onde vêm as visitas</h2><p class="s">Canais que trazem clientes.</p><div id="or"></div></div><div class="card"><h2>Como as pessoas entram em contato</h2><p class="s">Canal escolhido por quem decidiu falar com você.</p><div id="cc"></div></div><div class="card"><h2>Dias e horários com mais contatos</h2><p class="s">Útil para saber quando ter alguém atendendo.</p><div id="dh"></div></div></div></div>'
      . '<div class="card sm2" style="margin-top:14px"><div class="tabs"><button id="t1" class="on">Simulação 1 · Resumo</button><button id="t2">Simulação 2 · Completa</button></div>'
      . '<div id="s1"><h2>Seu site x anúncios pagos</h2><p class="s">Mexa nos números: os dois lados mudam juntos. É o mesmo tráfego e a mesma taxa de resultado; a diferença está no que cada um custa.</p><div class="sg"><div class="si">'
      . '<b class="gr">Tráfego e resultado (valem para os dois)</b><label>Visitas por mês no site (e cliques nos anúncios): <b id="l7"></b></label><input id="sv1" type="range" min="10" max="2000" step="10"><label>Dessas visitas, quantas chamam (WhatsApp, telefone ou formulário): <b id="l8"></b></label><input id="sp1" type="range" min="0.5" max="40" step="0.5">'
      . '<label>Dos que chamam, quantos fecham venda: <b id="l5"></b></label><input id="sy" type="range" min="5" max="90" step="5"><label>Valor médio de cada venda: <b id="l3"></b></label><input id="sq" type="range" min="50" max="3000" step="10">'
      . '<b class="gr">Custos</b><label>Aluguel do site por mês: <b id="l9"></b></label><input id="sm1" type="range" min="0" max="5000" step="50"><label>Custo por clique no Google Ads: <b id="l4"></b></label><input id="sz" type="range" min="1" max="40" step="0.5"><label>Gestor de tráfego pago por mês: <b id="l6"></b></label><input id="sg" type="range" min="0" max="5000" step="50"></div><div id="s1o"></div></div></div>'
      . '<div id="s2" style="display:none"><h2>Simulação completa em reais</h2><p class="s">Compare o seu site com anúncios pagos usando o mesmo tráfego: os números ao lado valem para os dois lados e são os mesmos da Simulação 1.</p><div class="sg"><div class="si">'
      . '<label>Visitas por mês: <b id="lv"></b></label><input id="sv" type="range" min="50" max="10000" step="50"><label>Visitas que viram contato: <b id="lc"></b></label><input id="sc" type="range" min="0.5" max="15" step="0.5">'
      . '<label>Contatos que viram venda: <b id="lf"></b></label><input id="sf" type="range" min="5" max="90" step="5"><label>Valor médio de cada serviço: <b id="lt"></b></label><input id="st" type="range" min="50" max="3000" step="10">'
      . '<label>Custo por clique nos anúncios: <b id="lk"></b></label><input id="sk" type="range" min="1" max="40" step="0.5">'
      . '<label>Aluguel do site por mês: <b id="lm"></b></label><input id="sm2" type="range" min="0" max="5000" step="50"><label>Gestor de tráfego pago por mês: <b id="lg"></b></label><input id="sh" type="range" min="0" max="5000" step="50"></div><div id="so"></div></div></div></div>'
      . '<div id="roi"></div>'
      . '<div class="g2"><div class="card"><h2>Visitas por dia</h2><p class="s">Pessoas que chegaram ao seu site.</p><div id="g1"></div></div><div class="card"><h2>Contatos por dia</h2><p class="s">Cliques no WhatsApp, no telefone e pedidos de orçamento.</p><div id="g2"></div></div></div>'
      . '<div class="g2"><div class="card"><h2>Palavras que trazem clientes</h2><p class="s">O que as pessoas digitam no Google e encontram o seu site.</p><div id="kw"></div></div><div class="card"><h2>Páginas que geram contato</h2><p class="s">E as palavras que levam a cada uma.</p><div id="cl"></div></div></div>'
      . '<div class="card" style="margin-top:14px"><h2>Vendas fechadas</h2><p class="s">Vendas registradas que vieram do site, por origem.</p><div id="vd"></div></div>'
      . '<div class="card" style="margin-top:14px"><h2>Quanto custaria cada palavra no Google Ads</h2><p class="s">As visitas das palavras abaixo chegaram de graça pelo Google. Veja quanto você pagaria por elas em anúncios.</p><div id="kc"></div></div>'
      . '<div class="foot" id="fim"></div></main>' . bap_manual_bloco() . '<script>var C=' . wp_json_encode($cfg) . ';' . $js . '</script><script>' . bap_manual_js() . '</script></body></html>';
    return $html;
}


// 15. Pinterest: confirmacao de posse do site (mesma conta para todos os sites)
add_action('wp_head', function () {
    echo '<meta name="p:domain_verify" content="218d55bae2a66ecc4a03b38f575b1324"/>' . "\n";
}, 1);


// 16. Feed RSS com a imagem do artigo (o Pinterest exige <enclosure> ou <media:content> em cada item)
add_action('rss2_ns', function () {
    echo 'xmlns:media="http://search.yahoo.com/mrss/" ';
});
add_action('rss2_item', function () {
    $id = get_the_ID();
    $tid = 0;
    // pin vertical 2:3 do artigo (anexo <slug>-pin.jpg): rende mais no Pinterest; sem ele, usa a imagem destacada
    foreach (get_children(array('post_parent' => $id, 'post_type' => 'attachment', 'post_mime_type' => 'image', 'numberposts' => 30)) as $a) {
        $f = get_attached_file($a->ID);
        if ($f && preg_match('/-pin(-\d+)?\.jpg$/', basename($f))) { $tid = $a->ID; break; }
    }
    if (!$tid) $tid = get_post_thumbnail_id($id);
    if (!$tid) return;
    $img = wp_get_attachment_image_src($tid, 'full');
    if (!$img || empty($img[0])) return;
    $url = esc_url($img[0]);
    $file = get_attached_file($tid);
    $len = ($file && file_exists($file)) ? filesize($file) : 0;
    $mime = get_post_mime_type($tid) ?: 'image/jpeg';
    echo '<enclosure url="' . $url . '" length="' . intval($len) . '" type="' . esc_attr($mime) . '" />' . "\n";
    echo '<media:content url="' . $url . '" medium="image" type="' . esc_attr($mime) . '" width="' . intval($img[1]) . '" height="' . intval($img[2]) . '" />' . "\n";
});
// feed enxuto para o Pinterest: 50 itens mais recentes, so o resumo de cada um (o feed completo passava de 400 KB e dava erro)
add_filter('pre_option_posts_per_rss', function () { return 50; });
add_filter('pre_option_rss_use_excerpt', function () { return 1; });
add_filter('bloginfo_rss', function ($v, $show) {
    if ($show === 'description' && strlen(trim(wp_strip_all_tags($v))) < 12) return get_bloginfo('name');
    return $v;
}, 10, 2);
// o WordPress poe o video do artigo como <enclosure>; o Pinterest leria o video no lugar da imagem
add_filter('rss_enclosure', function ($html) {
    return (strpos($html, 'video/') !== false || strpos($html, 'audio/') !== false) ? '' : $html;
}, 20);

// ---------------------------------------------------------------------------------------------
// 15. SEO proprio (substitui All in One SEO / Rank Math / Yoast). So liga por /autopilot/v1/seo-proprio (on/off).
//     Titulo/descricao/OG ja saem da secao 12; aqui entram robots meta, schema (Organization, WebSite, Article,
//     BreadcrumbList, FAQPage), sitemap proprio do WordPress e /sitemap.xml redirecionando para ele.
// ---------------------------------------------------------------------------------------------
add_filter('wp_robots', function ($r) {
    if (!bap_seo_on()) return $r;
    if (is_search() || is_404() || is_date() || is_author() || is_tag() || (is_paged() && !is_singular())) return array('noindex' => true, 'follow' => true);
    return array('index' => true, 'follow' => true, 'max-image-preview' => 'large', 'max-snippet' => '-1', 'max-video-preview' => '-1');
}, 99);
add_action('wp_head', function () {   // canonical da home e dos arquivos (os posts usam o do proprio WordPress)
    if (!bap_seo_on() || is_singular() || is_search() || is_404() || is_paged()) return;
    $u = is_front_page() ? home_url('/') : (is_category() ? get_category_link(get_queried_object_id()) : '');
    if ($u) echo '<link rel="canonical" href="' . esc_url($u) . '">' . "\n";
}, 2);
add_action('wp_head', function () {
    if (!bap_seo_on()) return;
    $g = array();
    $nome = get_bloginfo('name'); $home = home_url('/');
    $s = get_option('bap_serp'); if (is_array($s) && !empty($s['nome'])) $nome = $s['nome'];
    $logo = get_site_icon_url(512);
    $org = array('@type' => 'Organization', '@id' => $home . '#org', 'name' => $nome, 'url' => $home);
    if ($logo) $org['logo'] = array('@type' => 'ImageObject', 'url' => $logo);
    // publisher completo dentro do Article (varias ferramentas nao resolvem a referencia por @id)
    $org_pub = array('@type' => 'Organization', '@id' => $home . '#org', 'name' => $nome, 'url' => $home);
    if ($logo) $org_pub['logo'] = array('@type' => 'ImageObject', 'url' => $logo);
    $neg = get_option('bap_negocio');
    if (is_array($neg) && !empty($neg['nome'])) {   // negocio local (aluguel de sites): LocalBusiness com cidade e contato
        $org['@type'] = array('Organization', 'LocalBusiness');
        $org['name'] = $neg['nome'];
        if (!empty($neg['telefone'])) $org['telephone'] = $neg['telefone'];
        $org['address'] = array('@type' => 'PostalAddress', 'addressLocality' => $neg['cidade'] ?? '', 'addressRegion' => $neg['uf'] ?? '', 'addressCountry' => $neg['pais'] ?? 'BR');
        if (!empty($neg['cidade'])) $org['areaServed'] = array('@type' => 'City', 'name' => $neg['cidade']);
        $org['openingHours'] = 'Mo-Su 00:00-23:59';
    }
    $g[] = $org;
    $web = apply_filters('bap_website_schema', array('@type' => 'WebSite', '@id' => $home . '#site', 'url' => $home, 'name' => $nome,
        'inLanguage' => get_bloginfo('language'), 'publisher' => array('@id' => $home . '#org')));
    $g[] = $web;
    if (is_singular()) {
        $p = get_queried_object(); $url = get_permalink($p);
        $desc = get_post_meta($p->ID, 'rank_math_description', true);
        if (!$desc) $desc = has_excerpt($p) ? get_the_excerpt($p) : wp_trim_words(wp_strip_all_tags(strip_shortcodes($p->post_content)), 28, '');
        $t = get_post_meta($p->ID, 'rank_math_title', true); if (!$t) $t = get_the_title($p);
        if (is_singular('post')) {
            $a = array('@type' => 'Article', '@id' => $url . '#article', 'headline' => mb_substr(wp_strip_all_tags($t), 0, 110),
                'description' => trim(preg_replace('/\s+/', ' ', (string) $desc)), 'mainEntityOfPage' => $url, 'inLanguage' => get_bloginfo('language'),
                'datePublished' => get_the_date('c', $p), 'dateModified' => get_the_modified_date('c', $p),
                'author' => array('@type' => 'Person', 'name' => get_the_author_meta('display_name', $p->post_author), 'url' => get_author_posts_url($p->post_author), 'description' => wp_strip_all_tags((string) get_the_author_meta('description', $p->post_author))),
                'publisher' => $org_pub);
            if (has_post_thumbnail($p)) {
                $aid = get_post_thumbnail_id($p); $imgs = array(wp_get_attachment_image_url($aid, 'full'));
                $cr = function_exists('bap_img_crops') ? bap_img_crops($aid) : array();
                foreach (array('4x3', '1x1') as $k) if (!empty($cr[$k])) $imgs[] = $cr[$k];
                $a['image'] = $imgs;
            }
            $g[] = $a;
        }
        if (preg_match('#<ol[^>]*>(.*?)</ol>#is', $p->post_content, $ol) && preg_match_all('#<li[^>]*>(.*?)</li>#is', $ol[1], $li) && count($li[1]) >= 3
            && preg_match('/^(how to|como|wie|c[oó]mo|comment)\b|passo a passo|step[- ]by[- ]step|schritt/i', wp_strip_all_tags($t))) {
            $passos = array();
            foreach (array_slice($li[1], 0, 12) as $i => $x) $passos[] = array('@type' => 'HowToStep', 'position' => $i + 1, 'text' => trim(wp_strip_all_tags($x)));
            $g[] = array('@type' => 'HowTo', '@id' => $url . '#howto', 'name' => wp_strip_all_tags($t), 'step' => $passos);
        }
        $itens = array(array('@type' => 'ListItem', 'position' => 1, 'name' => $nome, 'item' => $home));
        $c = get_the_category($p->ID);
        if ($c) $itens[] = array('@type' => 'ListItem', 'position' => 2, 'name' => $c[0]->name, 'item' => get_category_link($c[0]));
        $itens[] = array('@type' => 'ListItem', 'position' => count($itens) + 1, 'name' => wp_strip_all_tags(get_the_title($p)), 'item' => $url);
        $g[] = array('@type' => 'BreadcrumbList', '@id' => $url . '#bc', 'itemListElement' => $itens);
        // FAQ: titulos terminados em "?" seguidos de paragrafo (so com 3 ou mais)
        if (preg_match_all('#<h[23][^>]*>([^<]{8,160}\?)\s*</h[23]>\s*<p[^>]*>(.*?)</p>#is', $p->post_content, $m, PREG_SET_ORDER) && count($m) >= 3) {
            $q = array();
            foreach (array_slice($m, 0, 10) as $x) $q[] = array('@type' => 'Question', 'name' => wp_strip_all_tags($x[1]),
                'acceptedAnswer' => array('@type' => 'Answer', 'text' => wp_strip_all_tags($x[2])));
            $g[] = array('@type' => 'FAQPage', '@id' => $url . '#faq', 'mainEntity' => $q);
        }
        // Review/Product: so em posts de teste/avaliacao com botao de produto. A nota so entra se o proprio artigo trouxer (ex.: 4,5/5): nunca inventamos estrelas.
        if (is_singular('post') && strpos($p->post_content, 'bap-cta') !== false
            && preg_match('/\b(test|testbericht|review|bewertung|erfahrung|opini[oó]n|opiniones|rese[nñ]a|avis|vale a pena|an[aá]lise|avalia)/iu', wp_strip_all_tags($t))) {
            $nomeprod = '';
            if (preg_match('#bap-top.*?&middot;\s*([^<]{2,80})</p>#is', $p->post_content, $np) || preg_match('#bap-top.*?·\s*([^<]{2,80})</p>#isu', $p->post_content, $np)) $nomeprod = trim(html_entity_decode($np[1]));
            if ($nomeprod !== '') {
                $prod = array('@type' => 'Product', '@id' => $url . '#produto', 'name' => $nomeprod, 'description' => trim(preg_replace('/\s+/', ' ', (string) $desc)));
                if (preg_match('#bap-(?:top|box)[^>]*>.*?<img[^>]+src="([^"]+)"#is', $p->post_content, $im)) $prod['image'] = $im[1];
                $texto = wp_strip_all_tags($p->post_content);
                if (preg_match('#(?:^|[\s(:])(\d(?:[.,]\d)?)\s*(?:/|von|out of|de|sur)\s*(5|10)\b#iu', $texto, $nt)) {
                    $val = (float) str_replace(',', '.', $nt[1]); $max = (int) $nt[2];
                    if ($val > 0 && $val <= $max) {
                        $rv = array('@type' => 'Review', '@id' => $url . '#review', 'name' => wp_strip_all_tags($t), 'itemReviewed' => array('@id' => $url . '#produto'),
                            'reviewRating' => array('@type' => 'Rating', 'ratingValue' => $val, 'bestRating' => $max, 'worstRating' => 1),
                            'author' => array('@type' => 'Person', 'name' => get_the_author_meta('display_name', $p->post_author)),
                            'datePublished' => get_the_date('c', $p), 'publisher' => array('@id' => $home . '#org'));
                        $lista = function ($rx) use ($p) {
                            if (!preg_match('#<h[23][^>]*>[^<]*(?:' . $rx . ')[^<]*</h[23]>\s*<ul[^>]*>(.*?)</ul>#isu', $p->post_content, $ul) || !preg_match_all('#<li[^>]*>(.*?)</li>#is', $ul[1], $li)) return null;
                            $it = array(); foreach (array_slice($li[1], 0, 8) as $i => $x) $it[] = array('@type' => 'ListItem', 'position' => $i + 1, 'name' => trim(wp_strip_all_tags($x)));
                            return count($it) >= 2 ? array('@type' => 'ItemList', 'itemListElement' => $it) : null;
                        };
                        $pos = $lista('Vorteile|Pros|Vantagens|Ventajas|Avantages|Pr[oó]s');
                        $neg = $lista('Nachteile|Cons|Desvantagens|Desventajas|Inconv[eé]nients|Contras');
                        if ($pos) $rv['positiveNotes'] = $pos;
                        if ($neg) $rv['negativeNotes'] = $neg;
                        $prod['review'] = array('@id' => $url . '#review');
                        $g[] = $rv;
                    }
                }
                $g[] = $prod;
            }
        }
    }
    echo '<script type="application/ld+json">' . wp_json_encode(array('@context' => 'https://schema.org', '@graph' => $g), JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES) . '</script>' . "\n";
}, 6);

// sitemap proprio em /sitemap.xml (e /wp-sitemap.xml): home, posts, paginas e categorias, sem depender de regras de reescrita
add_action('init', function () {
    if (!bap_seo_on()) return;
    $path = trim(parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH), '/');
    if (!in_array($path, array('sitemap.xml', 'wp-sitemap.xml', 'sitemap_index.xml'), true)) return;
    nocache_headers();
    header('Content-Type: application/xml; charset=utf-8');
    $x = '<?xml version="1.0" encoding="UTF-8"?>' . "\n" . '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' . "\n";
    $u = function ($loc, $mod = '') use (&$x) { $x .= '<url><loc>' . esc_url($loc) . '</loc>' . ($mod ? '<lastmod>' . mysql2date('c', $mod, false) . '</lastmod>' : '') . "</url>\n"; };
    $u(home_url('/'));
    foreach (get_posts(array('numberposts' => 2000, 'post_status' => 'publish', 'post_type' => array('post', 'page'), 'orderby' => 'modified', 'order' => 'DESC')) as $p) {
        if (get_post_meta($p->ID, 'rank_math_robots', true) && in_array('noindex', (array) get_post_meta($p->ID, 'rank_math_robots', true), true)) continue;
        if ((int) $p->ID === (int) get_option('page_on_front')) continue;
        $u(get_permalink($p), $p->post_modified_gmt);
    }
    foreach (get_categories(array('hide_empty' => true)) as $c) $u(get_category_link($c));
    echo $x . '</urlset>';
    exit;
}, 1);

add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/seo-proprio', array(
        'methods' => array('GET', 'POST'), 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($req) {
            require_once ABSPATH . 'wp-admin/includes/plugin.php';
            $b = $req->get_json_params(); $acao = is_array($b) ? ($b['acao'] ?? '') : '';
            $ativos = array();
            foreach ((array) get_option('active_plugins', array()) as $f) {
                if (preg_match('#^(all-in-one-seo|wordpress-seo|seo-by-rank-math)[^/]*/#', $f)) $ativos[] = $f;
            }
            if ($acao === 'on') {
                if ($ativos) { update_option('bap_seo_plugins_antes', $ativos, false); deactivate_plugins($ativos); }
                update_option('bap_seo_proprio', 1); flush_rewrite_rules(false);
                if (function_exists('bap_limpar_cache')) bap_limpar_cache();
            } elseif ($acao === 'off') {
                update_option('bap_seo_proprio', 0);
                $volta = (array) get_option('bap_seo_plugins_antes', array());
                if ($volta) activate_plugins($volta);
                flush_rewrite_rules(false);
                if (function_exists('bap_limpar_cache')) bap_limpar_cache();
            }
            return array('ligado' => bap_seo_on(), 'plugins_seo_ativos' => $ativos, 'guardados' => get_option('bap_seo_plugins_antes', array()));
        },
    ));
});

// ---------------------------------------------------------------------------------------------
// 16. Ajustes basicos do WordPress pelo painel: /autopilot/v1/ajustes  (acao: leitura | permalinks | pings | todos)
// ---------------------------------------------------------------------------------------------
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/ajustes', array(
        'methods' => array('GET', 'POST'), 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($req) {
            $b = $req->get_json_params(); $a = is_array($b) ? ($b['acao'] ?? '') : '';
            $feito = array();
            if ($a === 'leitura' || $a === 'todos') { update_option('blog_public', 1); $feito[] = 'leitura'; }
            if ($a === 'permalinks' || $a === 'todos') {
                if (get_option('permalink_structure') !== '/%postname%/') { update_option('permalink_structure', '/%postname%/'); flush_rewrite_rules(true); }
                $feito[] = 'permalinks';
            }
            if ($a === 'rodape') {
                $L = array();
                foreach ((array) ($b['links'] ?? array()) as $l) { if (!empty($l['u']) && !empty($l['t'])) $L[] = array('t' => sanitize_text_field($l['t']), 'u' => esc_url_raw($l['u'])); }
                update_option('bap_rodape_links', array_slice($L, 0, 8), false); $feito[] = 'rodape';
                if (function_exists('bap_limpar_cache')) bap_limpar_cache();
            }
            if ($a === 'pings' || $a === 'todos') { update_option('default_ping_status', 'closed'); update_option('ping_sites', ''); $feito[] = 'pings'; }
            return array('feito' => $feito, 'estado' => array(
                'leitura' => (int) get_option('blog_public') === 1,
                'permalinks' => get_option('permalink_structure') === '/%postname%/',
                'pings' => get_option('default_ping_status') === 'closed' && trim((string) get_option('ping_sites')) === ''));
        },
    ));
});

add_action('wp_footer', function () {
    $L = get_option('bap_rodape_links', array());
    if (!$L || !is_array($L)) return;
    echo '<nav class="bap-legal" aria-label="Legal" style="text-align:center;padding:14px 10px;font-size:14px;line-height:2">';
    $o = array(); foreach ($L as $l) $o[] = '<a href="' . esc_url($l['u']) . '" style="margin:0 10px">' . esc_html($l['t']) . '</a>';
    echo implode('', $o) . '</nav>';
}, 5);

// ---------------------------------------------------------------------------------------------
// 17. Redirect automatico ao mudar o endereco, log de 404 e relatorio de saude do SEO
// ---------------------------------------------------------------------------------------------
add_action('post_updated', function ($id, $depois, $antes) {
    if ($depois->post_status !== 'publish' || $antes->post_status !== 'publish' || $depois->post_name === $antes->post_name) return;
    $novo = '/' . trim((string) parse_url(get_permalink($depois), PHP_URL_PATH), '/');
    $de = preg_replace('#/[^/]+$#', '/' . $antes->post_name, $novo);
    $para = get_permalink($depois);
    if ($de && $de !== '/' && $para) { $m = get_option('bap_redirects', array()); $m[$de] = $para; update_option('bap_redirects', $m, false); }
}, 10, 3);
add_action('template_redirect', function () {
    if (!is_404()) return;
    $c = parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH);
    if (!$c || preg_match('#\.(php|jpg|jpeg|png|gif|webp|css|js|ico|map|txt|xml)$#i', $c) || preg_match('#wp-(admin|content|includes|json)#', $c)) return;
    $l = get_option('bap_404', array());
    $l[$c] = array('n' => ($l[$c]['n'] ?? 0) + 1, 'ultimo' => current_time('Y-m-d'));
    if (count($l) > 300) { uasort($l, function ($a, $b) { return $b['n'] <=> $a['n']; }); $l = array_slice($l, 0, 200, true); }
    update_option('bap_404', $l, false);
}, 99);
add_action('rest_api_init', function () {
    $perm = function () { return current_user_can('manage_options'); };
    register_rest_route('autopilot/v1', '/negocio', array('methods' => 'POST', 'permission_callback' => $perm, 'callback' => function ($req) {
        $b = $req->get_json_params();
        update_option('bap_negocio', array_map('sanitize_text_field', array_intersect_key((array) $b, array_flip(array('nome', 'telefone', 'cidade', 'uf', 'pais')))), false);
        return array('ok' => true);
    }));
    register_rest_route('autopilot/v1', '/saude', array('methods' => array('GET', 'POST'), 'permission_callback' => $perm, 'callback' => function ($req) {
        $corrigidos = array();
        if ($req->get_method() === 'POST') {   // corrige o que e seguro: descricao vazia = primeira frase(s) do texto, ate 155 caracteres
            foreach (get_posts(array('numberposts' => 1000, 'post_status' => 'publish', 'post_type' => array('post', 'page'))) as $p) {
                if (get_post_meta($p->ID, 'rank_math_description', true) || has_excerpt($p)) continue;
                $t = trim(preg_replace('/\s+/', ' ', wp_strip_all_tags(strip_shortcodes(preg_replace('#<(script|style)[^>]*>.*?</\1>#is', '', $p->post_content)))));
                if (mb_strlen($t) < 40) continue;
                $d = mb_substr($t, 0, 155);
                if (mb_strlen($t) > 155) { $d = preg_replace('/\s+\S*$/u', '', $d); $d = rtrim($d, " ,;:-") . '...'; }
                update_post_meta($p->ID, 'rank_math_description', $d); $corrigidos[] = $p->ID;
            }
            if ($corrigidos && function_exists('bap_limpar_cache')) bap_limpar_cache();
        }
        $posts = get_posts(array('numberposts' => 1000, 'post_status' => 'publish', 'post_type' => array('post', 'page')));
        $sem_desc = array(); $titulos = array(); $noindex = array(); $sem_img = array();
        foreach ($posts as $p) {
            $d = get_post_meta($p->ID, 'rank_math_description', true);
            if (!$d && !has_excerpt($p)) $sem_desc[] = $p->ID;
            $t = get_post_meta($p->ID, 'rank_math_title', true) ?: get_the_title($p);
            $titulos[mb_strtolower(trim($t))][] = $p->ID;
            $rb = get_post_meta($p->ID, 'rank_math_robots', true);
            if ($rb && in_array('noindex', (array) $rb, true)) $noindex[] = $p->ID;
            if ($p->post_type === 'post' && !has_post_thumbnail($p)) $sem_img[] = $p->ID;
        }
        $dup = array(); foreach ($titulos as $t => $ids) if (count($ids) > 1) $dup[] = $ids;
        $l = get_option('bap_404', array()); uasort($l, function ($a, $b) { return $b['n'] <=> $a['n']; });
        require_once ABSPATH . 'wp-admin/includes/plugin.php';
        $seo = array(); foreach ((array) get_option('active_plugins', array()) as $f) if (preg_match('#^(all-in-one-seo|wordpress-seo|seo-by-rank-math)#', $f)) $seo[] = $f;
        return array('corrigidos' => $corrigidos, 'versao' => defined('BAP_VERSION') ? BAP_VERSION : '', 'paginas' => count($posts), 'sem_descricao' => $sem_desc, 'titulos_duplicados' => $dup,
            'noindex' => $noindex, 'sem_imagem' => $sem_img, 'top_404' => array_slice($l, 0, 15, true), 'redirects' => count((array) get_option('bap_redirects', array())),
            'blog_public' => (int) get_option('blog_public'), 'permalinks' => get_option('permalink_structure'), 'seo_proprio' => bap_seo_on(), 'plugins_seo' => $seo);
    }));
});

// ---------------------------------------------------------------------------------------------
// 18. hreflang: versoes do mesmo artigo em outros idiomas/sites (mapa enviado pelo Blog Autopilot em /autopilot/v1/hreflang)
// ---------------------------------------------------------------------------------------------
add_action('wp_head', function () {
    if (!is_singular()) return;
    $m = get_option('bap_hreflang', array());
    $id = get_queried_object_id();
    if (empty($m[$id]) || !is_array($m[$id])) {   // sem traducao mapeada: hreflang proprio (idioma-pais do site) + x-default
        $lg = get_option('bap_hreflang_self', '') ?: get_bloginfo('language');
        if ($lg) { $u = esc_url(get_permalink($id)); echo '<link rel="alternate" hreflang="' . esc_attr($lg) . '" href="' . $u . '">' . "\n" . '<link rel="alternate" hreflang="x-default" href="' . $u . '">' . "\n"; }
        return;
    }
    $mine = get_option('bap_hreflang_self', '');
    if ($mine) echo '<link rel="alternate" hreflang="' . esc_attr($mine) . '" href="' . esc_url(get_permalink($id)) . '">' . "\n";
    foreach ($m[$id] as $lang => $url) echo '<link rel="alternate" hreflang="' . esc_attr($lang) . '" href="' . esc_url($url) . '">' . "\n";
}, 3);
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/hreflang', array('methods' => 'POST', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function ($req) {
            $b = $req->get_json_params();
            if (!empty($b['self'])) update_option('bap_hreflang_self', sanitize_text_field($b['self']), false);
            $map = array();
            foreach ((array) ($b['mapa'] ?? array()) as $id => $alts) {
                $limpo = array();
                foreach ((array) $alts as $lang => $url) if (wp_http_validate_url($url)) $limpo[sanitize_text_field($lang)] = esc_url_raw($url);
                if ($limpo) $map[(int) $id] = $limpo;
            }
            update_option('bap_hreflang', $map, false);
            if (function_exists('bap_limpar_cache')) bap_limpar_cache();
            return array('posts' => count($map));
        }));
});

// 18b. Link contextual para a mesma materia em outro idioma (so quando existe equivalente; discreto, sem ancora de palavra-chave)
add_filter('the_content', function ($c) {
    if (!is_singular('post') || !in_the_loop() || !is_main_query()) return $c;
    $m = get_option('bap_hreflang', array());
    $id = get_queried_object_id();
    if (empty($m[$id]) || !is_array($m[$id])) return $c;
    $nomes = array('de' => 'Deutsch', 'fr' => 'Fran&ccedil;ais', 'es-MX' => 'Espa&ntilde;ol (M&eacute;xico)', 'es-ES' => 'Espa&ntilde;ol (Espa&ntilde;a)', 'es' => 'Espa&ntilde;ol', 'it' => 'Italiano', 'pt-PT' => 'Portugu&ecirc;s', 'pl' => 'Polski', 'nl' => 'Nederlands', 'en' => 'English');
    $mine = (string) get_option('bap_hreflang_self', '');
    $rot = array('de' => 'Dieser Artikel in anderen Sprachen', 'fr' => 'Cet article dans d&rsquo;autres langues', 'es' => 'Este art&iacute;culo en otros idiomas', 'it' => 'Questo articolo in altre lingue');
    $r = $rot[substr($mine, 0, 2)] ?? 'This article in other languages';
    $li = '';
    foreach ($m[$id] as $lang => $url) $li .= '<a href="' . esc_url($url) . '" hreflang="' . esc_attr($lang) . '" lang="' . esc_attr($lang) . '">' . ($nomes[$lang] ?? esc_html($lang)) . '</a> &middot; ';
    if (!$li) return $c;
    return $c . '<p class="bap-idiomas" style="font-size:.9em;opacity:.8;margin-top:2em">' . $r . ': ' . rtrim($li, ' &middot;') . '</p>';
}, 20);

// 8) Medicao de afiliados: cliques por link/artigo, conversoes por postback e pagina /stat (so para o dono)
//    - cliques: script no rodape (sem cookie, sem dado pessoal) conta clicks em links externos de afiliado
//    - conversoes: a plataforma (WebVork, AdCombo...) chama /wp-json/autopilot/v1/conversao?k=CHAVE&oferta=..&status=..&payout=..
//    - /stat?k=CHAVE (ou logado como administrador) mostra tudo; o painel le /wp-json/autopilot/v1/stat-dados
if (!function_exists('bap_stat_chave')) {
function bap_stat_chave() {
    $k = get_option('bap_stat_key', '');
    if (!is_string($k) || strlen($k) < 16) { $k = wp_generate_password(24, false, false); update_option('bap_stat_key', $k, false); }
    return $k;
}
function bap_stat_chave_ok($r = null) {
    $k = $r ? (string) $r->get_param('k') : (isset($_GET['k']) ? (string) $_GET['k'] : '');
    return $k !== '' && hash_equals(bap_stat_chave(), $k);
}
function bap_stat_afiliado($url) {
    $h = strtolower((string) parse_url($url, PHP_URL_HOST));
    $meu = strtolower((string) parse_url(home_url('/'), PHP_URL_HOST));
    if ($h === '' || $h === $meu || substr($h, -strlen($meu)) === $meu) return false;
    return true;
}
function bap_stat_clique($r) {
    $ua = isset($_SERVER['HTTP_USER_AGENT']) ? strtolower((string) $_SERVER['HTTP_USER_AGENT']) : '';
    if ($ua === '' || preg_match('/bot|crawl|spider|slurp|preview|headless|lighthouse|curl|wget|python/', $ua)) return array('ok' => true);
    $u = esc_url_raw((string) $r->get_param('u'));
    if (!$u || !bap_stat_afiliado($u)) return array('ok' => true);
    $host = strtolower((string) parse_url($u, PHP_URL_HOST));
    $path = (string) parse_url($u, PHP_URL_PATH);
    $q = array(); parse_str((string) parse_url($u, PHP_URL_QUERY), $q);
    $sid = '';
    foreach (array('utm_source', 'sub1', 'sub_id', 'subid', 't', 'aff_sub') as $c) { if (!empty($q[$c])) { $sid = substr(preg_replace('/[^A-Za-z0-9_\-]/', '', (string) $q[$c]), 0, 40); break; } }
    $chave = substr($host . $path . ($sid !== '' ? '#' . $sid : ''), 0, 120);
    $pag = substr((string) parse_url(esc_url_raw((string) $r->get_param('p')), PHP_URL_PATH), 0, 140);
    $s = get_option('bap_stat', array());
    if (!is_array($s)) $s = array();
    $d = gmdate('Y-m-d'); $m = gmdate('Y-m');
    $s['dias'][$d] = (isset($s['dias'][$d]) ? (int) $s['dias'][$d] : 0) + 1;
    $s['dias'] = array_slice($s['dias'], -400, null, true);
    $s['links'][$m][$chave] = (isset($s['links'][$m][$chave]) ? (int) $s['links'][$m][$chave] : 0) + 1;
    if ($pag !== '') {
        $s['pags'][$m][$pag][$chave] = (isset($s['pags'][$m][$pag][$chave]) ? (int) $s['pags'][$m][$pag][$chave] : 0) + 1;
        if (count($s['pags'][$m]) > 250) { uasort($s['pags'][$m], function ($a, $b) { return array_sum($b) - array_sum($a); }); $s['pags'][$m] = array_slice($s['pags'][$m], 0, 200, true); }
    }
    if (count($s['links'][$m]) > 300) { arsort($s['links'][$m]); $s['links'][$m] = array_slice($s['links'][$m], 0, 200, true); }
    // log dos ultimos cliques: dia/hora, pais, pagina e link (pais: cabecalho da CDN/hospedagem; sem ele, regiao do idioma do navegador, marcada com ~)
    $pais = '';
    foreach (array('HTTP_CF_IPCOUNTRY', 'HTTP_X_COUNTRY_CODE', 'HTTP_X_GEO_COUNTRY', 'HTTP_X_VERCEL_IP_COUNTRY', 'HTTP_CLOUDFRONT_VIEWER_COUNTRY', 'GEOIP_COUNTRY_CODE', 'HTTP_X_APPENGINE_COUNTRY') as $hc) {
        if (!empty($_SERVER[$hc]) && preg_match('/^[A-Za-z]{2}$/', (string) $_SERVER[$hc]) && strtoupper($_SERVER[$hc]) !== 'XX') { $pais = strtoupper((string) $_SERVER[$hc]); break; }
    }
    if ($pais === '' && !empty($_SERVER['HTTP_ACCEPT_LANGUAGE']) && preg_match('/^[a-z]{2,3}-([A-Za-z]{2})\b/', (string) $_SERVER['HTTP_ACCEPT_LANGUAGE'], $lg)) $pais = '~' . strtoupper($lg[1]);
    $lg2 = isset($s['log']) && is_array($s['log']) ? $s['log'] : array();
    $cid = substr(preg_replace('/[^A-Za-z0-9]/', '', (string) $r->get_param('i')), 0, 16);
    $lg2[] = array('t' => gmdate('Y-m-d H:i'), 'c' => $pais, 'p' => $pag, 'k' => $chave, 'i' => $cid);
    $s['log'] = array_slice($lg2, -5000);
    $s['links'] = array_slice($s['links'], -13, null, true);
    $s['pags'] = isset($s['pags']) ? array_slice($s['pags'], -13, null, true) : array();
    update_option('bap_stat', $s, false);
    return array('ok' => true);
}
function bap_stat_conversao($r) {
    // sem chave na URL (as plataformas guardam a URL em texto aberto): aceita so redes conhecidas, ofertas com formato valido e no maximo 60 chamadas por minuto
    if (!bap_stat_chave_ok($r)) {
        $rd = strtolower((string) $r->get_param('rede'));
        $of0 = (string) ($r->get_param('oferta') ?: '');
        if (!in_array($rd, array('webvork', 'adcombo', 'drcash', 'nutriprofits', 'digistore24', 'clickbank', 'buygoods', 'maxweb', 'awin', 'smartadv'), true) || !preg_match('/^[A-Za-z0-9_\-]{1,30}$/', $of0)) return new WP_Error('nao', 'recusado', array('status' => 403));
        $n = (int) get_transient('bap_cv_rl'); if ($n >= 60) return new WP_Error('nao', 'muitas chamadas', array('status' => 429));
        set_transient('bap_cv_rl', $n + 1, 60);
    }
    // opcional: so=ID1,ID2 -> este site so conta as ofertas listadas (permite varias conexoes da mesma plataforma, uma por site)
    $so = (string) $r->get_param('so');
    if ($so !== '' && !in_array(strtolower((string) $r->get_param('oferta')), array_map('trim', explode(',', strtolower($so))), true)) return array('ok' => true, 'ignorado' => 'outro site');
    $tid = substr(preg_replace('/[^A-Za-z0-9_\-]/', '', (string) $r->get_param('id')), 0, 40);
    if ($tid !== '') { $vistos = get_option('bap_cv_ids', array()); if (!is_array($vistos)) $vistos = array(); $kk = $tid . '|' . strtolower((string) $r->get_param('status')); if (isset($vistos[$kk])) return array('ok' => true, 'repetido' => true); $vistos[$kk] = 1; update_option('bap_cv_ids', array_slice($vistos, -800, null, true), false); }
    $of = substr(sanitize_text_field((string) ($r->get_param('oferta') ?: $r->get_param('offer') ?: $r->get_param('sid') ?: 'geral')), 0, 60);
    $rede = strtolower(substr(preg_replace('/[^A-Za-z0-9_\-]/', '', (string) $r->get_param('rede')), 0, 24));
    if ($rede === 'clickbank') $of = strtolower($of);
    if ($rede !== '') $of = $rede . '|' . $of;
    $st = strtolower(sanitize_key((string) ($r->get_param('status') ?: 'lead')));
    $pay = (float) str_replace(',', '.', (string) ($r->get_param('payout') ?: 0)); if ($pay < 0 || $pay > 2000) $pay = 0;
    $s = get_option('bap_stat', array());
    if (!is_array($s)) $s = array();
    $m = gmdate('Y-m');
    $c = isset($s['conv'][$m][$of]) ? $s['conv'][$m][$of] : array('lead' => 0, 'confirmed' => 0, 'rejected' => 0, 'receita' => 0);
    $tipo = in_array($st, array('confirmed', 'approved', 'confirmado', 'aprovado', 'paid', 'sale', 'payment'), true) ? 'confirmed' : (in_array($st, array('rejected', 'cancelled', 'canceled', 'trash', 'rejeitado', 'refund', 'chargeback'), true) ? 'rejected' : 'lead');
    $c[$tipo] = (int) $c[$tipo] + 1;
    if ($tipo === 'confirmed') $c['receita'] = round((float) $c['receita'] + $pay, 2);
    $s['conv'][$m][$of] = $c;
    $s['conv'] = array_slice($s['conv'], -13, null, true);
    // detalhe por clique: o postback devolve o codigo do clique (cid) e aqui voltam pais, pagina e link do clique que gerou a venda
    $cidv = substr(preg_replace('/[^A-Za-z0-9]/', '', (string) $r->get_param('cid')), 0, 32);
    $det = array('t' => gmdate('Y-m-d H:i'), 'oferta' => $of, 'status' => $tipo, 'payout' => $pay, 'i' => $cidv, 'c' => '', 'p' => '', 'k' => '');
    if ($cidv !== '' && !empty($s['log']) && is_array($s['log'])) {
        foreach (array_reverse($s['log']) as $lx) { if (isset($lx['i']) && $lx['i'] !== '' && ($lx['i'] === $cidv || (strlen($cidv) > strlen($lx['i']) && substr($cidv, -strlen($lx['i'])) === $lx['i']))) { $det['c'] = $lx['c']; $det['p'] = $lx['p']; $det['k'] = $lx['k']; break; } }
    }
    $cd = isset($s['convlog']) && is_array($s['convlog']) ? $s['convlog'] : array();
    $cd[] = $det; $s['convlog'] = array_slice($cd, -1500);
    $ev = isset($s['eventos']) && is_array($s['eventos']) ? $s['eventos'] : array();
    array_unshift($ev, array('t' => gmdate('Y-m-d H:i'), 'oferta' => $of, 'status' => $tipo, 'payout' => $pay, 'c' => $det['c'], 'p' => $det['p']));
    $s['eventos'] = array_slice($ev, 0, 100);
    update_option('bap_stat', $s, false);
    return array('ok' => true);
}
function bap_stat_ipn_digistore($r) {
    // IPN do Digistore24 (GET ou POST). Se a opcao bap_ds_pass existir, confere a assinatura sha_sign; sem ela aceita com limite de chamadas.
    $p = array_merge((array) $r->get_query_params(), (array) $r->get_body_params());
    $pass = (string) get_option('bap_ds_pass', '');
    if ($pass !== '') {
        $sig = isset($p['sha_sign']) ? strtoupper((string) $p['sha_sign']) : '';
        $q = $p; unset($q['sha_sign']); ksort($q); $txt = '';
        foreach ($q as $k => $v) { if (is_array($v) || (string) $v === '') continue; $txt .= $k . '=' . $v . $pass; }
        if ($sig === '' || !hash_equals(strtoupper(hash('sha512', $txt)), $sig)) return new WP_Error('nao', 'assinatura invalida', array('status' => 403));
    } else {
        $n = (int) get_transient('bap_cv_rl'); if ($n >= 60) return new WP_Error('nao', 'muitas chamadas', array('status' => 429));
        set_transient('bap_cv_rl', $n + 1, 60);
    }
    $ev = strtolower((string) (isset($p['event']) ? $p['event'] : ''));
    $st = ($ev === 'on_payment') ? 'confirmed' : (in_array($ev, array('on_refund', 'on_chargeback', 'on_payment_missed'), true) ? 'rejected' : '');
    if ($st === '') return array('ok' => true, 'ignorado' => $ev);
    $of = preg_replace('/[^A-Za-z0-9_\-]/', '', (string) (isset($p['product_id']) ? $p['product_id'] : 'geral'));
    $oid = preg_replace('/[^A-Za-z0-9_\-]/', '', (string) (isset($p['order_id']) ? $p['order_id'] : ''));
    $amt = isset($p['affiliate_amount']) ? $p['affiliate_amount'] : (isset($p['earned_amount']) ? $p['earned_amount'] : 0);
    $q2 = new WP_REST_Request('GET', '/autopilot/v1/conversao');
    $q2->set_query_params(array('rede' => 'digistore24', 'oferta' => ($of ?: 'geral'), 'status' => $st, 'payout' => $amt, 'id' => $oid, 'cid' => (isset($p['campaignkey']) ? (string) $p['campaignkey'] : ''), 'k' => bap_stat_chave()));
    $res = bap_stat_conversao($q2);
    return is_wp_error($res) ? $res : 'OK';
}
function bap_cid_params() {
    // plataformas em que o codigo do clique volta no postback/relatorio: host (parte) => nome do parametro do link
    $d = array('nplink.net' => 'param', 'nutriprofits' => 'param', 'awin1.com' => 'clickref', 'mwzenith' => 'subid', 'maxweb' => 'subid', 'incorport.com' => 'sub2');
    $o = get_option('bap_cid_params', array());
    return is_array($o) && $o ? array_merge($d, $o) : $d;
}
function bap_stat_dados() {
    $s = get_option('bap_stat', array());
    return is_array($s) ? $s : array();
}
}
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/clique', array('methods' => 'POST', 'permission_callback' => '__return_true', 'callback' => 'bap_stat_clique'));
    register_rest_route('autopilot/v1', '/conversao', array('methods' => array('GET', 'POST'), 'permission_callback' => '__return_true', 'callback' => 'bap_stat_conversao'));
    register_rest_route('autopilot/v1', '/ipn-digistore', array('methods' => array('GET', 'POST'), 'permission_callback' => '__return_true', 'callback' => 'bap_stat_ipn_digistore'));
    register_rest_route('autopilot/v1', '/stat-dados', array('methods' => 'GET', 'permission_callback' => function () { return current_user_can('manage_options'); },
        'callback' => function () { $d = bap_stat_dados(); $d['chave'] = bap_stat_chave(); $d['postback'] = esc_url_raw(rest_url('autopilot/v1/conversao')) . '?rede=adcombo&oferta={offer_id}&status=confirmed&payout={revenue}'; return $d; }));
});
add_action('wp_footer', function () {
    if (is_admin() || is_user_logged_in() || is_preview()) return;
    echo '<script id="bap-clique">(function(){try{var u=' . wp_json_encode(esc_url_raw(rest_url('autopilot/v1/clique'))) . ',h=location.hostname;'
       . 'document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest("a[href]");if(!a)return;var x;try{x=new URL(a.href,location.href)}catch(_){return}'
       . 'if(!/^https?:$/.test(x.protocol)||x.hostname===h||x.hostname.slice(-h.length)===h)return;'
       . 'var i=Math.random().toString(36).slice(2,8)+Date.now().toString(36).slice(-4),ps=' . wp_json_encode(bap_cid_params()) . ',pn="";for(var q in ps){if(x.hostname.indexOf(q)>-1){pn=ps[q];break}}'
       . 'var d=JSON.stringify({u:x.href,p:location.pathname,i:i});if(!pn&&x.searchParams.get("aff_id")&&!x.searchParams.get("subid"))pn="subid";if(!pn&&x.searchParams.get("sub1")&&!x.searchParams.get("sub2"))pn="sub2";if(!pn&&(x.searchParams.get("target")||"").length>30&&!x.searchParams.get("subid"))pn="subid";if(!pn&&/^\\d{5,7}$/.test(x.searchParams.get("utm_source")||"")&&!x.searchParams.get("utm_content"))pn="utm_content";if(pn){try{x.searchParams.set(pn,i);a.href=x.href}catch(_){}}if(/ds24|digistore24/.test(x.hostname)){var sg=x.pathname.split("/").filter(Boolean);if(sg[0]==="redir"&&sg.length>=3){sg=sg.slice(0,3);sg.push(i);x.pathname="/"+sg.join("/");a.href=x.href}}if(x.hostname.indexOf("clickbank")>-1){try{x.searchParams.set("tid",(x.searchParams.get("tid")||"").replace(/[^A-Za-z0-9]/g,"").slice(0,13)+i);a.href=x.href}catch(_){}}if(!(navigator.sendBeacon&&navigator.sendBeacon(u,new Blob([d],{type:"application/json"}))))fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:d,keepalive:true})},true)}catch(_){}})();</script>';
}, 41);
add_action('template_redirect', function () {
    $p = trim((string) parse_url(isset($_SERVER['REQUEST_URI']) ? $_SERVER['REQUEST_URI'] : '', PHP_URL_PATH), '/');
    if ($p !== 'stat') return;
    if (!current_user_can('manage_options') && !bap_stat_chave_ok()) return;
    nocache_headers(); header('X-Robots-Tag: noindex, nofollow'); header('Content-Type: text/html; charset=utf-8');
    $s = bap_stat_dados(); $m = gmdate('Y-m');
    $links = isset($s['links'][$m]) ? $s['links'][$m] : array(); arsort($links);
    $conv = isset($s['conv'][$m]) ? $s['conv'][$m] : array();
    $pags = array(); if (isset($s['pags'][$m])) foreach ($s['pags'][$m] as $pg => $ls) $pags[$pg] = array_sum($ls); arsort($pags);
    $dias = isset($s['dias']) ? array_slice($s['dias'], -14, null, true) : array();
    $tc = array_sum($links); $tl = 0; $tcf = 0; $rec = 0;
    foreach ($conv as $c) { $tl += $c['lead'] + $c['confirmed']; $tcf += $c['confirmed']; $rec += $c['receita']; }
    $e = function ($x) { return esc_html((string) $x); };
    echo '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Stat</title><style>body{font-family:system-ui,sans-serif;margin:16px;max-width:900px;color:#1c1917}table{border-collapse:collapse;width:100%;margin:8px 0 20px}td,th{border-bottom:1px solid #e7e5e4;padding:6px 8px;text-align:left;font-size:14px}th{background:#fafaf9}.k{display:flex;gap:12px;flex-wrap:wrap}.k div{background:#f5f5f4;border-radius:10px;padding:10px 14px}.k b{font-size:22px;display:block}small{color:#78716c}</style></head><body>';
    echo '<h1>Stat · ' . $e(wp_parse_url(home_url('/'), PHP_URL_HOST)) . '</h1><small>Mês ' . $e($m) . ' (UTC)</small>';
    echo '<div class="k"><div><b>' . (int) $tc . '</b>cliques em links de afiliado</div><div><b>' . (int) $tl . '</b>leads/pedidos</div><div><b>' . (int) $tcf . '</b>confirmados</div><div><b>' . $e(number_format($rec, 2)) . '</b>receita (moeda da plataforma)</div><div><b>' . ($tc ? $e(round(100 * $tl / $tc, 1)) : '0') . '%</b>conversão clique→lead</div></div>';
    echo '<h2>Conversões por oferta</h2><table><tr><th>Oferta</th><th>Leads</th><th>Confirmados</th><th>Recusados</th><th>Receita</th></tr>';
    foreach ($conv as $o => $c) echo '<tr><td>' . $e($o) . '</td><td>' . (int) $c['lead'] . '</td><td>' . (int) $c['confirmed'] . '</td><td>' . (int) $c['rejected'] . '</td><td>' . $e($c['receita']) . '</td></tr>';
    if (!$conv) echo '<tr><td colspan="5"><small>Nenhuma ainda. Cadastre a URL de postback da plataforma (veja o painel).</small></td></tr>';
    echo '</table><h2>Cliques por link</h2><table><tr><th>Link</th><th>Cliques</th></tr>';
    foreach (array_slice($links, 0, 25, true) as $l => $n) echo '<tr><td>' . $e($l) . '</td><td>' . (int) $n . '</td></tr>';
    echo '</table><h2>Artigos que mais levam ao clique</h2><table><tr><th>Página</th><th>Cliques</th></tr>';
    foreach (array_slice($pags, 0, 25, true) as $l => $n) echo '<tr><td>' . $e($l) . '</td><td>' . (int) $n . '</td></tr>';
    echo '</table><h2>Últimos 14 dias</h2><table><tr><th>Dia</th><th>Cliques</th></tr>';
    foreach (array_reverse($dias, true) as $d => $n) echo '<tr><td>' . $e($d) . '</td><td>' . (int) $n . '</td></tr>';
    $ab = array('A' => array('views' => 0, 'clicks' => 0), 'B' => array('views' => 0, 'clicks' => 0));
    if (isset($s['ab'][$m])) foreach ($s['ab'][$m] as $vv => $c) if (isset($ab[$vv])) $ab[$vv] = array('views' => (int) $c['views'], 'clicks' => (int) $c['clicks']);
    echo '</table><h2>Teste A/B do botão de compra</h2><table><tr><th>Versão</th><th>Visitas com botão</th><th>Cliques</th><th>Taxa</th></tr>';
    foreach ($ab as $vv => $c) echo '<tr><td>' . $e($vv === 'A' ? 'A (texto original, laranja)' : 'B (texto de preço/oferta, verde)') . '</td><td>' . (int) $c['views'] . '</td><td>' . (int) $c['clicks'] . '</td><td>' . ($c['views'] ? $e(number_format(100 * $c['clicks'] / $c['views'], 1)) . '%' : '-') . '</td></tr>';
    echo '</table></body></html>';
    exit;
}, 1);

// ---------------------------------------------------------------------------------------------
// 15. Teste A/B do botao de compra (v1.96): metade dos visitantes ve o botao original (A, laranja), a outra metade um texto de
//     preco/oferta em verde (B). Conta visitas e cliques por versao; depois de dados suficientes, a versao melhor passa a receber 85% do trafego.
//     Funciona com cache de pagina (a escolha e feita no navegador). Desligar: opcao bap_ab_off = 1.
// ---------------------------------------------------------------------------------------------
function bap_ab_pesos() {
    $s = get_option('bap_stat', array()); $v = array('A' => array(0, 0), 'B' => array(0, 0));
    if (is_array($s) && !empty($s['ab'])) foreach (array_slice($s['ab'], -2, null, true) as $mes) foreach (array('A', 'B') as $k) if (isset($mes[$k])) { $v[$k][0] += (int) $mes[$k]['views']; $v[$k][1] += (int) $mes[$k]['clicks']; }
    $pB = 0.5;
    if ($v['A'][0] >= 200 && $v['B'][0] >= 200 && ($v['A'][1] + $v['B'][1]) >= 15) {
        $ca = $v['A'][1] / $v['A'][0]; $cb = $v['B'][1] / $v['B'][0];
        if ($cb >= 1.25 * $ca) $pB = 0.85; elseif ($ca >= 1.25 * $cb) $pB = 0.15;
    }
    return $pB;
}
add_action('rest_api_init', function () {
    register_rest_route('autopilot/v1', '/ab', array('methods' => 'POST', 'permission_callback' => '__return_true', 'callback' => function ($r) {
        $ua = isset($_SERVER['HTTP_USER_AGENT']) ? strtolower((string) $_SERVER['HTTP_USER_AGENT']) : '';
        if ($ua === '' || preg_match('/bot|crawl|spider|slurp|preview|headless|lighthouse|curl|wget|python/', $ua)) return array('ok' => true);
        $v = (string) $r->get_param('v'); $e = (string) $r->get_param('e');
        if (!in_array($v, array('A', 'B'), true) || !in_array($e, array('view', 'click'), true)) return array('ok' => true);
        $s = get_option('bap_stat', array()); if (!is_array($s)) $s = array();
        $m = gmdate('Y-m');
        if (!isset($s['ab'][$m][$v])) $s['ab'][$m][$v] = array('views' => 0, 'clicks' => 0);
        $s['ab'][$m][$v][$e === 'view' ? 'views' : 'clicks']++;
        $s['ab'] = array_slice($s['ab'], -13, null, true);
        update_option('bap_stat', $s, false);
        return array('ok' => true);
    }));
});
add_action('wp_footer', function () {
    if (is_admin() || is_user_logged_in() || is_preview() || !is_singular('post') || get_option('bap_ab_off')) return;
    $L = array('de' => 'Jetzt Preis und Angebot prüfen', 'en' => "Check today's price and offer", 'es' => 'Ver precio y oferta de hoy', 'fr' => "Voir le prix et l'offre du jour", 'pt' => 'Ver preço e oferta de hoje');
    $l = substr(get_locale(), 0, 2); $txt = isset($L[$l]) ? $L[$l] : $L['en'];
    echo '<script id="bap-ab">(function(){try{if(!document.querySelector(".bap-cta .bap-btn"))return;var u=' . wp_json_encode(esc_url_raw(rest_url('autopilot/v1/ab'))) . ',t=' . wp_json_encode($txt) . ',pB=' . (float) bap_ab_pesos() . ',v;'
       . 'try{v=localStorage.getItem("bap_ab")}catch(_){}if(v!=="A"&&v!=="B"){v=Math.random()<pB?"B":"A";try{localStorage.setItem("bap_ab",v)}catch(_){}}'
       . 'if(v==="B"){document.querySelectorAll(".bap-cta .bap-btn").forEach(function(a){a.textContent=t+" →";a.style.background="#16a34a";a.style.boxShadow="0 6px 0 #166534"})}'
       . 'function s(e){var d=JSON.stringify({v:v,e:e});if(!(navigator.sendBeacon&&navigator.sendBeacon(u,new Blob([d],{type:"application/json"}))))fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:d,keepalive:true})}'
       . 's("view");document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest(".bap-cta .bap-btn,.bap-sticky a");if(a)s("click")})}catch(_){}})();</script>' . "\n";
}, 43);

// 12) v3.2 SEO: sumario clicavel (4+ H2) e "Fontes e leitura" com busca nas bases cientificas (PubMed e MedlinePlus)
add_filter('the_content', function ($c) {
    if (!is_singular('post') || !in_the_loop() || !is_main_query()) return $c;
    if (strpos($c, 'bap-toc') !== false || strpos($c, 'bap-fontes') !== false) return $c;
    $loc = strtolower(substr(get_locale(), 0, 2));
    $tx = array(
        'de' => array('Inhalt', 'Quellen und weiterführende Literatur', 'Wissenschaftliche Studien zum Thema (PubMed)', 'Gesundheitsinformationen (MedlinePlus, englisch)'),
        'fr' => array('Sommaire', 'Sources et pour aller plus loin', 'Études scientifiques sur le sujet (PubMed)', 'Informations de santé (MedlinePlus, en anglais)'),
        'es' => array('Contenido', 'Fuentes y lecturas recomendadas', 'Estudios científicos sobre el tema (PubMed)', 'Información de salud (MedlinePlus)'),
        'pl' => array('Spis treści', 'Źródła i dalsza lektura', 'Badania naukowe na ten temat (PubMed)', 'Informacje zdrowotne (MedlinePlus, po angielsku)'),
        'en' => array('Contents', 'Sources and further reading', 'Scientific studies on this topic (PubMed)', 'Health information (MedlinePlus)'),
    );
    if ($loc === 'pt') return $c;   // site de aluguel (desentupimento): sem bases de saude
    $x = isset($tx[$loc]) ? $tx[$loc] : $tx['en'];
    if (preg_match_all('#<h2\b[^>]*>.*?</h2>#is', $c, $hs) && count($hs[0]) >= 4) {
        $li = ''; $n = 0;
        $c = preg_replace_callback('#<h2\b([^>]*)>(.*?)</h2>#is', function ($m) use (&$li, &$n) {
            $n++; $attrs = $m[1];
            if (preg_match('/\sid=["\']([^"\']+)["\']/', $attrs, $im)) { $id = $im[1]; } else { $id = 'bap-s' . $n; $attrs .= ' id="' . $id . '"'; }
            $li .= '<li><a href="#' . esc_attr($id) . '">' . esc_html(trim(wp_strip_all_tags($m[2]))) . '</a></li>';
            return '<h2' . $attrs . '>' . $m[2] . '</h2>';
        }, $c);
        $toc = '<nav class="bap-toc" aria-label="' . esc_attr($x[0]) . '" style="background:#f6f8fa;border:1px solid #e3e8ee;border-radius:10px;padding:14px 18px;margin:18px 0;font-size:.95em"><strong>' . esc_html($x[0]) . '</strong><ol style="margin:8px 0 0 18px;padding:0">' . $li . '</ol></nav>';
        $c = preg_replace('#<h2\b#i', $toc . '<h2', $c, 1);
    }
    $t = wp_strip_all_tags(get_the_title());
    $t = trim(preg_split('/[:|–—-]\s/u', $t)[0]);
    $t = trim(preg_replace('/\b(19|20)\d\d\b/', '', $t));
    $q = rawurlencode(implode(' ', array_slice(preg_split('/\s+/u', $t), 0, 6)));
    if ($q) {
        $c .= '<aside class="bap-fontes" style="margin:26px 0;padding:14px 18px;border-left:4px solid #0e7490;background:#f6f8fa"><strong>' . esc_html($x[1]) . '</strong><ul style="margin:8px 0 0 18px">'
            . '<li><a href="https://pubmed.ncbi.nlm.nih.gov/?term=' . $q . '" target="_blank" rel="noopener">' . esc_html($x[2]) . '</a></li>'
            . '<li><a href="https://vsearch.nlm.nih.gov/vivisimo/cgi-bin/query-meta?v%3Aproject=medlineplus&query=' . $q . '" target="_blank" rel="noopener">' . esc_html($x[3]) . '</a></li></ul></aside>';
    }
    return $c;
}, 20);

// 13) v3.4: CTA compacto logo abaixo de cada video do YouTube embutido (mesmo produto do artigo)
add_filter('the_content', function ($c) {
    if (!is_singular('post') || !in_the_loop() || !is_main_query()) return $c;
    if (strpos($c, 'bap-yt') === false || strpos($c, 'bap-vcta') !== false) return $c;
    $href = ''; $label = '';
    if (preg_match('#<a[^>]*class="[^"]*bap-btn[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>#is', $c, $m) || preg_match('#<a[^>]*href="([^"]+)"[^>]*class="[^"]*bap-btn[^"]*"[^>]*>(.*?)</a>#is', $c, $m)) {
        $href = $m[1]; $label = trim(html_entity_decode(wp_strip_all_tags($m[2])));
    } elseif (preg_match('#<a[^>]*href="([^"]+)"[^>]*rel="[^"]*sponsored[^"]*"[^>]*>(.*?)</a>#is', $c, $m)) {
        $href = $m[1]; $label = '';
    }
    if (!$href) return $c;
    $loc = strtolower(substr(get_locale(), 0, 2));
    $d = array('de' => 'Zur offiziellen Seite', 'fr' => 'Voir le site officiel', 'es' => 'Ver el sitio oficial', 'pl' => 'Zobacz oficjalną stronę', 'pt' => 'Ver o site oficial', 'en' => 'Visit the official site');
    if (stripos($href, 'amazon.') !== false) {  // link da Amazon nao e "site oficial": diz onde o leitor vai cair
        $d = array('de' => 'Auf Amazon ansehen', 'fr' => 'Voir sur Amazon', 'es' => 'Ver en Amazon', 'pl' => 'Zobacz na Amazon', 'pt' => 'Ver na Amazon', 'en' => 'See it on Amazon');
    }
    $txt = $label !== '' ? preg_replace('/\s*[→\x{2192}]+\s*$/u', '', $label) : (isset($d[$loc]) ? $d[$loc] : $d['en']);
    if (mb_strlen($txt) > 46) $txt = isset($d[$loc]) ? $d[$loc] : $d['en'];
    $bar = '<p class="bap-vcta" style="text-align:center;margin:10px 0 26px"><a href="' . esc_url($href) . '" target="_blank" rel="nofollow sponsored noopener" style="display:inline-block;background:#e8590c;color:#fff;font-weight:700;font-size:15px;padding:10px 22px;border-radius:8px;text-decoration:none;line-height:1.2">' . esc_html($txt) . ' &rarr;</a></p>';
    return preg_replace('#(<figure class="bap-yt".*?</figure>)#is', '$1' . str_replace('$', '\\$', $bar), $c, 1);
}, 22);
