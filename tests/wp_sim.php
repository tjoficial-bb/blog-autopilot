<?php
define('ABSPATH','/tmp/');
$F=array();
function add_filter($h,$cb,$p=10,$n=1){global $F;$F[$h][]=array($cb,$n);}
function add_action($h,$cb,$p=10,$n=1){add_filter($h,$cb,$p,$n);}
function apply_filters($h,$v){global $F;$args=func_get_args();array_shift($args);foreach($F[$h]??[] as $f){$args[0]=call_user_func_array($f[0],array_slice($args,0,$f[1]));}return $args[0];}
function __($t){return apply_filters('gettext',$t,$t,'d');}
function get_option($k,$d=false){ if($k==='WPLANG'){ return __('x') ? 'de_DE' : 'de_DE'; } return $d;}
function home_url($p=''){return 'https://brasmed.de'.$p;}
function is_admin(){return false;}
function register_rest_route(){} function current_user_can(){return true;} function register_shutdown_function_(){}
function get_bloginfo($k){return __('lang') ? 'de-DE':'de-DE';} function wp_json_encode($x){return json_encode($x);} function get_locale(){return 'de_DE';}
foreach(['register_post_meta','is_singular','is_author','wp_safe_redirect','update_option','get_post_meta','wp_remote_post'] as $fn) if(!function_exists($fn)) eval("function $fn(){return null;}");
include $argv[1];
echo __('View Post'),"\n",__('Search'),"\n";
