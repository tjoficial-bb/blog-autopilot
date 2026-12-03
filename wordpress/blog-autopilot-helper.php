<?php
/**
 * Plugin Name: Blog Autopilot Helper
 * Description: Blog Autopilot: campos SEO (Rank Math/Yoast/All in One SEO) pela API, barra de CTA no celular, robots.txt liberado para IAs, /llms.txt e aviso IndexNow (Bing/ChatGPT) ao publicar.
 * Version: 1.5
 *
 * Instalacao: envie este arquivo para wp-content/mu-plugins/ (crie a pasta se nao existir).
 * Ou compacte em .zip e instale em Plugins > Adicionar novo > Enviar plugin.
 */

if (!defined('ABSPATH')) exit;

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
        'callback' => function () { return array('ok' => true, 'version' => '1.5'); },
    ));
});

// 0a) All in One SEO: copia titulo/descricao/palavra-foco enviados pelo sistema para o AIOSEO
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
function bap_indexnow_key() {
    $key = get_option('bap_indexnow_key');
    if (!$key) { $key = wp_generate_password(32, false, false); update_option('bap_indexnow_key', $key); }
    return $key;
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

// 2) Estilos dos blocos (resumo + barra fixa de CTA no celular)
add_action('wp_head', function () {
    if (!is_singular('post')) return;
    ?>
    <style>
      .bap-summary{background:#f5f5f4;border-radius:12px;padding:6px 20px;margin:20px 0}
      .bap-cta a:hover{filter:brightness(1.08);transform:translateY(-1px)}
      @media (max-width:700px){
        .bap-sticky{display:flex!important;position:fixed;bottom:0;left:0;right:0;z-index:9999;
          gap:10px;align-items:center;justify-content:space-between;background:#1c1917;color:#fff;
          padding:10px 14px;font:600 14px/1.3 system-ui,sans-serif;box-shadow:0 -4px 18px rgba(0,0,0,.25)}
        .bap-sticky a{background:#e8590c;color:#fff!important;padding:10px 14px;border-radius:8px;
          text-decoration:none;white-space:nowrap}
        body{padding-bottom:64px}
      }
    </style>
    <?php
});
